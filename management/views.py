from django.http import JsonResponse
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.utils.html import strip_tags
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.conf import settings
from django.views.decorators.csrf import csrf_exempt
from django.core.cache import cache
from django.db import connection, transaction
import logging
import random
import secrets
import json

logger = logging.getLogger(__name__)

from django.db.models import Max, F
from .models import RegistrationRequest, Profile, Student, Teacher, SystemSetting, BatchSequence, SystemStats
from .phone_utils import normalize_phone
from management.storage_service import supabase, delete_pledge, get_signed_url, get_public_url
from functools import wraps

def api_key_required(view_func):
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        api_key = request.headers.get('X-API-KEY')
        if api_key != settings.API_SECRET_KEY:
            return JsonResponse({"status": "error", "message": "Unauthorized: Invalid API Key"}, status=403)
        return view_func(request, *args, **kwargs)
    return _wrapped_view

# تم حذف دالة dashboard القديمة لنقل العمل إلى api_dashboard_stats وتطبيق المشرف (Flutter)

def generate_academic_number(role, batch_number=None):
    """
    توليد رقم أكاديمي تسلسلي لكل دفعة بشكل مستقل باستخدام جدول BatchSequence.
    """
    if role == "student":
        prefix = f"ST{batch_number}-" if batch_number else "ST-"
    elif role == "teacher":
        prefix = f"TC{batch_number}-" if batch_number else "TC-"
    else:
        prefix = "EX-"

    # استرجاع أو إنشاء سجل التسلسل لهذه الدفعة والدور
    seq, created = BatchSequence.objects.get_or_create(
        batch_number=batch_number or 0,
        role=role
    )
    
    # إذا كان السجل جديداً، نحاول التأكد من آخر رقم من جدول Profile (مرة واحدة فقط)
    if created:
        latest = Profile.objects.filter(academic_number__startswith=prefix).order_by('-academic_number').first()
        if latest:
            try:
                num_str = latest.academic_number.replace(prefix, "")
                if num_str.isdigit():
                    seq.last_number = int(num_str)
                    seq.save()
            except: pass

    # زيادة الرقم وحفظه
    seq.last_number = F('last_number') + 1
    seq.save()
    
    # نحتاج لعمل refresh للحصول على الرقم الفعلي بعد استخدام F()
    seq.refresh_from_db()
    
    return f"{prefix}{str(seq.last_number).zfill(4)}"

@csrf_exempt
@api_key_required
def approve_request(request, request_id):
    req = get_object_or_404(RegistrationRequest, id=request_id)

    if req.status != "pending":
        return JsonResponse({"status": "error", "message": "تمت معالجة الطلب مسبقاً."}, status=400)

    if req.role == "student" and not req.pledge_file_url:
        return JsonResponse({"status": "error", "message": "خطأ: لا يمكن قبول الطالب بدون صورة التعهد."}, status=400)

    # 1. تطبيع البريد والتحقق المبكر من عدم وجود حساب مسجل مسبقاً
    email_clean = (req.email or "").strip().lower()
    if Profile.objects.filter(email=email_clean).exists():
        return JsonResponse({"status": "error", "message": "هذا البريد مسجل مسبقاً"}, status=200)

    phone_n = normalize_phone(req.phone)
    if phone_n and Profile.objects.filter(phone=phone_n).exists():
        return JsonResponse({"status": "error", "message": "رقم الهاتف مسجل مسبقاً"}, status=200)

    pledge_file_url = req.pledge_file_url
    eligibility_proof_url = req.eligibility_proof
    created_user_id = None

    try:
        with transaction.atomic():
            academic_number = generate_academic_number(req.role, req.batch_number)
            private_code = str(random.randint(100000, 999999))

            user_data = {
                "email": email_clean,
                "password": private_code,
                "user_metadata": {
                    "full_name": req.full_name,
                    "role": req.role,
                    "academic_number": academic_number
                },
                "email_confirm": True
            }

            # 2. إنشاء أو تحديث حساب Supabase Auth
            # الاستراتيجية: حاول الإنشاء أولاً، وإذا فشل بسبب التكرار ابحث وحدّث
            user_id = None
            try:
                auth_res = supabase.auth.admin.create_user(user_data)
                if hasattr(auth_res, 'user') and auth_res.user:
                    user_id = auth_res.user.id
                elif isinstance(auth_res, dict):
                    user_id = auth_res.get('user', {}).get('id') or auth_res.get('id')
                created_user_id = user_id
                print(f"✅ تم إنشاء مستخدم جديد: {user_id}")

            except Exception as create_err:
                err_str = str(create_err).lower()
                # إذا كان الخطأ بسبب تكرار الإيميل → ابحث عنه وحدّثه
                if "already" in err_str or "registered" in err_str or "exists" in err_str or "duplicate" in err_str:
                    print(f"⚠️ المستخدم موجود مسبقاً، جاري البحث عنه وتحديثه...")
                    # تحسين: البحث عن المستخدم بشكل أسرع لتجنب الـ Timeout على Render
                    found_id = None
                    # تحسين ذكي: البحث عن المستخدم في قاعدة بياناتنا المحلية أولاً
                    # هذا أسرع بكثير ولا يستهلك ذاكرة الخادم
                    existing_p = Profile.objects.filter(email=email_clean).first()
                    if existing_p:
                        found_id = existing_p.id

                    # إذا لم نجده في قاعدة البيانات (حالة نادرة)، نبحث في أول صفحة من Supabase كخيار أخير
                    if not found_id:
                        res = supabase.auth.admin.list_users(page=1, per_page=50)
                        users = res if isinstance(res, list) else (getattr(res, 'users', []) or getattr(res, 'data', []))
                        for u in users:
                            u_email = (u.get('email') if isinstance(u, dict) else getattr(u, 'email', '')).strip().lower()
                            if u_email == email_clean:
                                found_id = (u.get('id') if isinstance(u, dict) else getattr(u, 'id', None))
                                break

                    if found_id:
                        update_res = supabase.auth.admin.update_user_by_id(str(found_id), user_data)
                        user_id = found_id
                        print(f"✅ تم تحديث المستخدم القديم: {user_id}")
                    else:
                        raise RuntimeError("البريد الإلكتروني مسجل مسبقاً في Supabase لكن تعذّر العثور عليه.")
                else:
                    # خطأ مختلف تماماً لا علاقة له بالتكرار
                    raise

            if not user_id:
                raise RuntimeError("فشل استلام رقم تعريف المستخدم من Supabase (User ID invalid).")

            # 3. الانتقال النهائي للـ Profile وحذف طلب المتقدمين
            defaults = {
                "full_name": req.full_name, "email": email_clean, "role": req.role,
                "academic_number": academic_number, "private_code": private_code,
                "joined_at": timezone.now(), "gender": req.gender, "phone": phone_n,
                "age": req.age, "academic_qualification": req.academic_qualification,
                "batch_number": req.batch_number
            }

            profile, created = Profile.objects.update_or_create(id=user_id, defaults=defaults)

            if req.role == "student":
                Student.objects.update_or_create(user=profile, defaults={"hifz_level": req.hifz_level})
            else:
                Teacher.objects.update_or_create(user=profile, defaults={
                    "can_cover_balance": req.can_cover_balance, "eligibility_proof": req.eligibility_proof,
                    "specialization": req.specialization
                })

            # 4. إرسال البريد
            try:
                html = render_to_string("emails/acceptance_email.html", {
                    "full_name": req.full_name, "academic_number": academic_number, "private_code": private_code,
                })
                email_msg = EmailMultiAlternatives(
                    subject="قبول طلب الانضمام -  ",
                    body=strip_tags(html), from_email=settings.EMAIL_HOST_USER, to=[email_clean],
                )
                email_msg.attach_alternative(html, "text/html")
                email_msg.send()
            except Exception:
                logger.exception("فشل إرسال بريد القبول للطلب %s", request_id)

            # 5. تحديث الإحصائيات (تقليل المتقدمين وزيادة المقبولين)
            stats = SystemStats.get_stats()
            if req.role == "student":
                stats.pending_students = F('pending_students') - 1
                stats.total_students = F('total_students') + 1
                if req.gender == "ذكر": stats.male_students = F('male_students') + 1
                else: stats.female_students = F('female_students') + 1
            else:
                stats.pending_teachers = F('pending_teachers') - 1
                stats.total_teachers = F('total_teachers') + 1
            stats.save()

            # 6. حذف الطلب بعد إتمام كافة التحديثات داخل المعاملة
            req_name = req.full_name
            req.delete()

        # اكتملت المعاملة وحُفظ الحساب، فلا نحذف المستخدم من Supabase لو فشل حذف الملف فقط
        created_user_id = None

        # 7. حذف ملف التعهد والمرفقات بعد نجاح المعاملة والتأكد من حفظ الحساب وحذف الطلب
        if pledge_file_url:
            delete_pledge(pledge_file_url)
        if eligibility_proof_url:
            delete_pledge(eligibility_proof_url)

        return JsonResponse({"status": "success", "message": f"تم قبول {req_name} بنجاح.", "academic_number": academic_number})

    except Exception:
        if created_user_id:
            try:
                supabase.auth.admin.delete_user(created_user_id)
            except Exception:
                logger.exception("فشل حذف مستخدم Supabase المعلق %s", created_user_id)
        logger.exception("Error in approve_request for request_id=%s", request_id)
        return JsonResponse({"status": "error", "message": "تعذر إتمام القبول"}, status=500)

@csrf_exempt
@api_key_required
def reject_request(request, request_id):
    req = get_object_or_404(RegistrationRequest, id=request_id)

    if request.method == "POST":
        import json
        reason = "تم رفض طلبكم لمخالفة الشروط."
        if request.content_type == 'application/json':
            try:
                data = json.loads(request.body)
                reason = data.get("reason", reason)
            except:
                pass
        else:
            reason = request.POST.get("reason", reason)
        try:
            # 1. إرسال بريد الرفض
            try:
                html = render_to_string("emails/rejection_email.html", {"full_name": req.full_name, "reason": reason})
                from django.core.mail import EmailMultiAlternatives
                email = EmailMultiAlternatives(
                    subject="نتيجة طلب التسجيل - المقراة  القرانية  العالمية ",
                    body=strip_tags(html), from_email=settings.EMAIL_HOST_USER, to=[req.email],
                )
                email.attach_alternative(html, "text/html")
                email.send()
            except: pass

            # 2. تحديث الإحصائيات (تقليل المتقدمين)
            stats = SystemStats.get_stats()
            if req.role == "student":
                stats.pending_students = F('pending_students') - 1
                if req.gender == "ذكر": stats.pending_male_students = F('pending_male_students') - 1
                else: stats.pending_female_students = F('pending_female_students') - 1
            else:
                stats.pending_teachers = F('pending_teachers') - 1
            stats.save()

            # 3. حذف الطلب والملفات نهائياً
            if req.pledge_file_url: delete_pledge(req.pledge_file_url)
            if req.eligibility_proof: delete_pledge(req.eligibility_proof)
            
            name = req.full_name
            req.delete()
            return JsonResponse({"status": "success", "message": f"تم رفض {name} وحذف طلبه."})
        except Exception as e:
            return JsonResponse({"status": "error", "message": str(e)}, status=500)

    return JsonResponse({"status": "error", "message": "Only POST allowed"}, status=405)
@api_key_required
def view_pledge(request, request_id):
    req = get_object_or_404(RegistrationRequest, id=request_id)
    url = get_signed_url(req.pledge_file_url, expires_in=600)
    if url:
        return JsonResponse({"status": "success", "url": url})
    return JsonResponse({"status": "error", "message": "File not found"}, status=404)

@api_key_required
def view_eligibility_proof(request, request_id):
    req = get_object_or_404(RegistrationRequest, id=request_id)
    url = get_signed_url(req.eligibility_proof, expires_in=600)
    if url:
        return JsonResponse({"status": "success", "url": url})
    return JsonResponse({"status": "error", "message": "File not found"}, status=404)

@csrf_exempt
@api_key_required
def assign_examiner(request, circle_id, teacher_id):
    try:
        teacher_profile = Profile.objects.get(id=teacher_id)
        examiner_auth_email = f"examiner_{teacher_id}@alquraan.com"
        
        examiner_exists = False
        user_id = None
        academic_number = None
        private_code = None
        
        # 1. Search for existing Profile (Most efficient)
        try:
            ex_profile = Profile.objects.filter(email=examiner_auth_email, role='examiner').first()
            if ex_profile:
                examiner_exists = True
                user_id = ex_profile.id
                academic_number = ex_profile.academic_number
                private_code = ex_profile.private_code
        except Exception:
            pass

        # 2. Search for existing Auth user as fallback (if not in Profile yet)
        if not examiner_exists:
            try:
                res = supabase.auth.admin.list_users()
                users = getattr(res, 'users', []) or getattr(res, 'data', [])
                for u in users:
                    u_email = getattr(u, 'email', None) or (u.get('email') if isinstance(u, dict) else None)
                    if u_email == examiner_auth_email:
                        examiner_exists = True
                        user_id = getattr(u, 'id', None) or (u.get('id') if isinstance(u, dict) else None)
                        break
            except Exception as e:
                print(f"List users error (ignoring): {e}")

        if not examiner_exists:
            academic_number = generate_academic_number("examiner")
            private_code = str(random.randint(100000, 999999))
            
            # 3. Create Auth user
            try:
                auth_res = supabase.auth.admin.create_user({
                    "email": examiner_auth_email,
                    "password": private_code,
                    "user_metadata": {
                        "full_name": teacher_profile.full_name,
                        "role": "examiner",
                        "academic_number": academic_number
                    },
                    "email_confirm": True
                })
                if hasattr(auth_res, 'user') and auth_res.user: 
                    user_id = auth_res.user.id
                elif isinstance(auth_res, dict): 
                    user_id = auth_res.get('user', {}).get('id') or auth_res.get('id')
            except Exception as e:
                return JsonResponse({"status": "error", "message": f"خطأ عند إنشاء حساب المختبر في Supabase (قد يكون الحساب موجوداً بالفعل): {e}"}, status=400)
            if not user_id:
                return JsonResponse({"status": "error", "message": "فشل استلام رقم تعريف المستخدم من Supabase"}, status=500)

            # 4. Create Profile
            try:
                defaults = {
                    "full_name": teacher_profile.full_name,
                    "email": examiner_auth_email,
                    "role": "examiner",
                    "academic_number": academic_number,
                    "private_code": private_code,
                    "joined_at": timezone.now(),
                    "gender": teacher_profile.gender,
                    "phone": teacher_profile.phone,
                }
                profile, created = Profile.objects.update_or_create(id=user_id, defaults=defaults)
            except Exception as e:
                return JsonResponse({"status": "error", "message": f"خطأ عند إنشاء البروفايل في قاعدة البيانات: {e}"}, status=500)
        else:
            try:
                ex_profile = Profile.objects.get(id=user_id)
                academic_number = ex_profile.academic_number
                
                # دائمًا توليد رقم سري جديد عند التعافي التلقائي أو إعادة التعيين لضمان دخوله الناجح
                private_code = str(random.randint(100000, 999999))
                try:
                    supabase.auth.admin.update_user_by_id(str(user_id), {"password": private_code})
                    ex_profile.private_code = private_code
                    ex_profile.save()
                except Exception as update_err:
                    # قد يكون المستخدم محذوفاً من Auth، نحاول إنشاءه
                    try:
                        supabase.auth.admin.create_user({
                            "email": examiner_auth_email,
                            "password": private_code,
                            "email_confirm": True,
                            "user_metadata": {
                                "full_name": teacher_profile.full_name,
                                "role": "examiner",
                                "academic_number": academic_number
                            }
                        })
                        ex_profile.private_code = private_code
                        ex_profile.save()
                    except Exception as fallback_err:
                        return JsonResponse({"status": "error", "message": f"خطأ غير متوقع في مصادقة الحساب (Update: {str(update_err)} | Create: {str(fallback_err)})"}, status=500)
                
            except Profile.DoesNotExist:
                # RECREATE PROFILE (Auto-heal)
                academic_number = generate_academic_number("examiner")
                private_code = str(random.randint(100000, 999999))
                try:
                    supabase.auth.admin.update_user_by_id(str(user_id), {
                        "password": private_code,
                        "user_metadata": {
                            "full_name": teacher_profile.full_name,
                            "role": "examiner",
                            "academic_number": academic_number
                        }
                    })
                    defaults = {
                        "full_name": teacher_profile.full_name,
                        "email": examiner_auth_email,
                        "role": "examiner",
                        "academic_number": academic_number,
                        "private_code": private_code,
                        "joined_at": timezone.now(),
                        "gender": teacher_profile.gender,
                        "phone": teacher_profile.phone,
                    }
                    Profile.objects.update_or_create(id=user_id, defaults=defaults)
                except Exception as heel_err:
                    return JsonResponse({"status": "error", "message": f"خطأ أثناء إعادة تهيئة المختبر المفقود: {heel_err}"}, status=500)

        # 5. Assign to Circle
        try:
            supabase.table("circles").update({"examiner_id": str(user_id)}).eq("id", str(circle_id)).execute()
        except Exception as e:
            return JsonResponse({"status": "error", "message": f"خطأ عند تحديث الحلقة في Supabase: {e}"}, status=500)

        # 6. Send Email (Optional step)
        try:
            html = render_to_string("emails/examiner_assignment.html", {
                "full_name": teacher_profile.full_name,
                "academic_number": academic_number,
                "private_code": private_code,
            })
            from django.core.mail import EmailMultiAlternatives
            email_msg = EmailMultiAlternatives(
                subject="تعيين كمُختبِر - المقرأة القرآنية العالمية",
                body=strip_tags(html),
                from_email=settings.EMAIL_HOST_USER,
                to=[teacher_profile.email],
            )
            email_msg.attach_alternative(html, "text/html")
            email_msg.send()
        except Exception as e:
            print(f"Email error (ignoring): {e}")

        return JsonResponse({"status": "success", "message": "تم التعيين وإرسال البيانات بنجاح."})

    except Exception as e:
        print(f"ASSIGN EXAMINER GLOBAL ERROR: {e}")
        return JsonResponse({"status": "error", "message": f"خطأ غير متوقع: {e}"}, status=500)

@csrf_exempt
@api_key_required
def remove_examiner(request, circle_id):
    try:
        # 1. Fetch circle to get examiner_id
        res = supabase.table("circles").select("examiner_id").eq("id", str(circle_id)).single().execute()
        if not getattr(res, 'data', None):
             return JsonResponse({"status": "error", "message": "الحلقة غير موجودة"}, status=404)
        
        examiner_id = res.data.get("examiner_id")
        
        # 2. Update circle
        supabase.table("circles").update({"examiner_id": None}).eq("id", str(circle_id)).execute()
        
        # 3. Lock out the examiner by changing their password so they can't login, preserving grades
        if examiner_id:
            try:
                import uuid
                new_code = str(uuid.uuid4()) # Complex password they won't know
                supabase.auth.admin.update_user_by_id(examiner_id, {"password": new_code})
                Profile.objects.filter(id=examiner_id).update(private_code=new_code)
            except Exception as e:
                print(f"Error locking out examiner auth/profile: {e}")
                pass
                
        return JsonResponse({"status": "success", "message": "تمت إزالة المُختبِر وإغلاق حسابه بنجاح"})
    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=500)

@csrf_exempt
@api_key_required
def api_dashboard_stats(request):
    """
    API للإحصائيات المستخدمة في تطبيق فلاتر، تقرأ من جدول SystemStats لتكون فائقة السرعة.
    """
    if request.method == "GET":
        try:
            stats = SystemStats.get_stats()
            
            # في حال كانت الإحصائيات صفرية تماماً، قد نحتاج للمزامنة لأول مرة
            if stats.total_students == 0 and stats.total_teachers == 0:
                # إذا كان هناك بيانات فعلاً في الجداول الأخرى، نقوم بالمزامنة تلقائياً
                if Profile.objects.exists() or RegistrationRequest.objects.exists():
                    sync_system_stats_logic()
                    stats.refresh_from_db()

            return JsonResponse({
                "status": "success",
                "data": {
                    "teacherApplicants": stats.pending_teachers,
                    "studentApplicants": stats.pending_students,
                    "acceptedTeachers": stats.total_teachers,
                    "acceptedStudents": stats.total_students,
                    "unreadTeacherChats": stats.active_chats, 
                    "totalCircles": stats.total_circles,
                    # بيانات إضافية للفرز
                    "maleStudents": stats.male_students,
                    "femaleStudents": stats.female_students,
                }
            })
        except Exception as e:
            return JsonResponse({"status": "error", "message": f"خطأ في جلب الإحصائيات: {str(e)}"}, status=500)
            
    return JsonResponse({"status": "error", "message": "Method not allowed"}, status=405)

def sync_system_stats_logic():
    """
    منطق إعادة حساب الإحصائيات من الصفر ومزامنتها.
    """
    stats = SystemStats.get_stats()
    stats.pending_teachers = RegistrationRequest.objects.filter(role="teacher", status="pending").count()
    stats.pending_students = RegistrationRequest.objects.filter(role="student", status="pending").count()
    
    stats.pending_male_students = RegistrationRequest.objects.filter(role="student", status="pending", gender="ذكر").count()
    stats.pending_female_students = RegistrationRequest.objects.filter(role="student", status="pending", gender="أنثى").count()
    
    stats.total_teachers = Profile.objects.filter(role="teacher").count()
    stats.total_students = Profile.objects.filter(role="student").count()
    
    stats.male_students = Profile.objects.filter(role="student", gender="ذكر").count()
    stats.female_students = Profile.objects.filter(role="student", gender="أنثى").count()
    
    # جلب الحلقات والمحادثات
    with connection.cursor() as cursor:
        try:
            cursor.execute("SELECT COUNT(id) FROM circles;")
            stats.total_circles = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(id) FROM chats WHERE status = 'active'")
            stats.active_chats = cursor.fetchone()[0]
        except: pass
        
    stats.save()
    return stats

@csrf_exempt
@api_key_required
def api_sync_stats(request):
    """
    API لمزامنة الإحصائيات يدوياً.
    """
    try:
        sync_system_stats_logic()
        return JsonResponse({"status": "success", "message": "تمت إعادة مزامنة الإحصائيات بنجاح."})
    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=500)


@csrf_exempt
@api_key_required
def api_register(request, role):
    """
    API التسجيل من تطبيق فلاتر.
    """
    if role not in ["student", "teacher"]:
        return JsonResponse({"status": "error", "message": "الدور غير صحيح"}, status=400)
        
    if request.method == "POST":
        # التحقق من حالة التسجيل للطلاب
        settings = SystemSetting.get_settings()
        if role == "student" and not settings.student_registration_enabled:
            return JsonResponse({"status": "error", "message": "عذراً، التسجيل للطلاب مغلق حالياً."}, status=403)

        email = request.POST.get("email", "").strip().lower()
        full_name = request.POST.get("full_name", "").strip()
        
        if not email or not full_name:
            return JsonResponse({"status": "error", "message": "الاسم والبريد مطلوبان."}, status=400)
            
        if Profile.objects.filter(email=email).exists() or RegistrationRequest.objects.filter(email=email).exists():
            return JsonResponse({"status": "error", "message": "هذا البريد مسجل مسبقاً."}, status=400)
            
        try:
            from management.storage_service import upload_pledge, validate_image_file

            # التحقق من الملفات المرفقة قبل إنشاء الطلب أو رفع أي ملف
            try:
                if "pledge_file" in request.FILES:
                    validate_image_file(request.FILES["pledge_file"])
                if role == "teacher" and "eligibility_proof" in request.FILES:
                    validate_image_file(request.FILES["eligibility_proof"])
            except ValueError:
                return JsonResponse(
                    {"status": "error", "message": "الملف يجب أن يكون صورة بأقل من ٥ ميغابايت"},
                    status=200
                )

            obj = RegistrationRequest()
            obj.email = email
            obj.full_name = full_name
            obj.phone = normalize_phone(request.POST.get("phone", ""))
            obj.gender = request.POST.get("gender", "")
            obj.role = role
            obj.status = "pending"
            obj.created_at = timezone.now()
            obj.academic_qualification = request.POST.get("academic_qualification", "")
            age = request.POST.get("age", "")
            if age and age.isdigit(): obj.age = int(age)
                
            if role == "teacher":
                can_cover = request.POST.get("can_cover_balance")
                obj.can_cover_balance = (can_cover == 'true') if can_cover else False
                obj.specialization = request.POST.get("specialization", "")
            else:
                obj.hifz_level = request.POST.get("hifz_level", "")
                batch_num = request.POST.get("batch_number", "")
                if batch_num and batch_num.isdigit():
                    obj.batch_number = int(batch_num)
                else:
                    # إذا كان وضع الإدارة مفعل، نستخدم الرقم الافتراضي
                    settings = SystemSetting.get_settings()
                    if settings.batch_mode == 'admin':
                        obj.batch_number = settings.default_batch_number

            if "pledge_file" in request.FILES:
                obj.pledge_file_url = upload_pledge(request.FILES["pledge_file"])
                
            if role == "teacher" and "eligibility_proof" in request.FILES:
                obj.eligibility_proof = upload_pledge(request.FILES["eligibility_proof"])
                
            obj.save()

            # تحديث الإحصائيات (زيادة المتقدمين)
            stats = SystemStats.get_stats()
            if role == "student":
                gender = request.POST.get("gender", "")
                stats.pending_students = F('pending_students') + 1
                if gender == "ذكر": stats.pending_male_students = F('pending_male_students') + 1
                else: stats.pending_female_students = F('pending_female_students') + 1
            else:
                stats.pending_teachers = F('pending_teachers') + 1
            stats.save()

            return JsonResponse({
                "status": "success", 
                "message": "تم إرسال الطلب بنجاح! سيتم إخطارك بالنتيجة قريباً.",
                "id": str(obj.id)
            })
        except Exception as e:
            return JsonResponse({"status": "error", "message": str(e)}, status=500)
            
    return JsonResponse({"status": "error", "message": "Method not allowed"}, status=405)


@csrf_exempt
@api_key_required
def api_system_settings(request):
    """
    API لإدارة إعدادات النظام من تطبيق الأدمن.
    """
    settings = SystemSetting.get_settings()
    
    if request.method == "GET":
        return JsonResponse({
            "status": "success",
            "data": {
                "student_registration_enabled": settings.student_registration_enabled,
                "batch_mode": settings.batch_mode,
                "default_batch_number": settings.default_batch_number,
            }
        })
    
    elif request.method == "POST":
        try:
            # دعم البيانات القادمة كـ JSON أو Form Data
            if request.content_type == 'application/json':
                data = json.loads(request.body)
            else:
                data = request.POST

            if "student_registration_enabled" in data:
                val = data["student_registration_enabled"]
                settings.student_registration_enabled = (val == True or val == 'true')
            
            if "batch_mode" in data:
                settings.batch_mode = data["batch_mode"]
                
            if "default_batch_number" in data:
                settings.default_batch_number = int(data["default_batch_number"])
                
            settings.save()
            return JsonResponse({"status": "success", "message": "تم تحديث الإعدادات بنجاح."})
        except Exception as e:
            return JsonResponse({"status": "error", "message": str(e)}, status=500)

    return JsonResponse({"status": "error", "message": "Method not allowed"}, status=405)

@csrf_exempt
@api_key_required
def api_forgot_password(request):
    """
    API لطلب استعادة كلمة المرور من خلال إرسال كود جديد للبريد الإلكتروني.
    """
    if request.method != "POST":
        return JsonResponse({"status": "error", "message": "Method not allowed"}, status=405)

    generic_response = {
        "status": "success",
        "message": "إذا كان البريد مسجلاً فسيصلك رمز خلال دقائق.",
    }

    try:
        # دعم البيانات القادمة كـ JSON أو Form Data
        if request.content_type == 'application/json':
            data = json.loads(request.body)
        else:
            data = request.POST
            
        email_input = data.get("email", "").strip().lower()
        if not email_input:
            return JsonResponse({"status": "error", "message": "البريد الإلكتروني مطلوب."}, status=400)

        # حدّ زمني لكل بريد (60 ثانية)
        cache_key = f"pwreset:{email_input}"
        if not cache.add(cache_key, True, timeout=60):
            return JsonResponse(generic_response)

        # 1. البحث عن المستخدم في جدول Profile
        profile = Profile.objects.filter(email=email_input).first()
        if not profile:
            return JsonResponse(generic_response)

        # 2. توليد رمز جديد (6 أرقام)
        new_code = str(secrets.randbelow(900000) + 100000)

        # 3. تحديث الكود في قاعدة البيانات (Profile)
        profile.private_code = new_code
        profile.save()

        # 4. تحديث كلمة المرور في Supabase Auth لتطابق الرمز الجديد
        try:
            supabase.auth.admin.update_user_by_id(str(profile.id), {"password": new_code})
        except Exception as auth_err:
            print(f"Auth Update Error: {auth_err}")

        # 5. إرسال البريد الإلكتروني
        try:
            html = render_to_string("emails/reset_otp_email.html", {
                "full_name": profile.full_name,
                "otp_code": new_code,
            })
            email_msg = EmailMultiAlternatives(
                subject="رمز استعادة كلمة المرور - المقرأة القرآنية العالمية",
                body=strip_tags(html),
                from_email=settings.EMAIL_HOST_USER,
                to=[profile.email],
            )
            email_msg.attach_alternative(html, "text/html")
            email_msg.send()
        except Exception as email_err:
            print(f"Email Send Error: {email_err}")

        return JsonResponse(generic_response)

    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=500)



@csrf_exempt
def create_management_user(request):
    if request.method == 'POST':
        client_api_key = request.headers.get('X-API-KEY')
        if client_api_key != settings.API_SECRET_KEY:
            return JsonResponse({'message': 'Unauthorized'}, status=401)
            
        try:
            import requests
            data = json.loads(request.body)
            
            full_name = data.get('full_name')
            email = data.get('email', '').strip().lower()
            password = data.get('password')
            role = data.get('role')
            gender = data.get('gender')

            # 1. إضافة المستخدم إلى Supabase Auth
            user_id = None
            try:
                auth_res = supabase.auth.admin.create_user({
                    "email": email,
                    "password": password,
                    "user_metadata": {
                        "full_name": full_name,
                        "role": role,
                    },
                    "email_confirm": True
                })
                if hasattr(auth_res, 'user') and auth_res.user:
                    user_id = auth_res.user.id
                elif isinstance(auth_res, dict):
                    user_id = auth_res.get('user', {}).get('id') or auth_res.get('id')
            except Exception as e:
                err_str = str(e).lower()
                if "already" in err_str or "registered" in err_str or "exists" in err_str or "duplicate" in err_str:
                    res = supabase.auth.admin.list_users()
                    users = getattr(res, 'users', []) or getattr(res, 'data', [])
                    for u in users:
                        u_email = getattr(u, 'email', None) or (u.get('email') if isinstance(u, dict) else None)
                        if u_email and u_email.strip().lower() == email:
                            user_id = getattr(u, 'id', None) or (u.get('id') if isinstance(u, dict) else None)
                            break
                    if not user_id:
                        return JsonResponse({'message': 'هذا البريد مسجل مسبقاً.'}, status=400)
                    try:
                        supabase.auth.admin.update_user_by_id(str(user_id), {"password": password})
                    except: pass
                else:
                    return JsonResponse({'message': f'فشل إنشاء الحساب في Supabase Auth: {str(e)}'}, status=400)

            if not user_id:
                return JsonResponse({'message': 'فشل استلام رقم تعريف المستخدم من Supabase'}, status=500)

            # 2. إضافة المستخدم إلى جدول admins أو profiles
            from django.utils import timezone
            import random
            try:
                if role == 'admin' or role == 'super_admin' or role == 'management':
                    supabase.table('admins').upsert({
                        'id': user_id,
                        'full_name': full_name,
                        'email': email,
                        'created_at': timezone.now().isoformat()
                    }).execute()
                else:
                    supabase.table('profiles').upsert({
                        'id': user_id,
                        'full_name': full_name,
                        'email': email,
                        'role': role,
                        'gender': gender,
                        'joined_at': timezone.now().isoformat(),
                        'academic_number': f"MNG-{str(random.randint(1000, 9999))}",
                        'private_code': password
                    }).execute()
            except Exception as e:
                print(f"Error inserting into db: {e}")
                # قد يكون الجدول مختلف، نواصل الإرسال لجوجل سكريبت لتجنب الفشل التام

            # 3. إرسال إلى App Script
            payload = {
                'action': 'create_management_user',
                'full_name': full_name,
                'email': email,
                'password': password,
                'role': role,
                'gender': gender
            }
            
            try:
                response = requests.post(
                    settings.GOOGLE_APPS_SCRIPT_URL,
                    json=payload,
                    headers={'Content-Type': 'application/json'},
                    timeout=10
                )
            except Exception as e:
                pass # نتجاهل خطأ App Script طالما تمت الإضافة بنجاح في Supabase
            
            return JsonResponse({'message': 'User created successfully', 'data': {}}, status=200)
                
        except Exception as e:
            return JsonResponse({'message': str(e)}, status=500)
            
    return JsonResponse({'message': 'Method not allowed'}, status=405)

def get_financial_support_accounts():
    """
    قراءة حسابات الدعم مباشرة من جدول Supabase.
    لا يوجد أي تخزين محلي أو نموذج Django لهذه البيانات.
    """
    try:
        response = (
            supabase
            .table("financial_support_accounts")
            .select(
                "id, provider_name, account_holder_name, is_divided, "
                "account_yemeni, account_saudi, account_dollar, "
                "account_north_yemeni, account_north_saudi, account_north_dollar, "
                "account_south_yemeni, account_south_saudi, account_south_dollar, "
                "created_at"
            )
            .order("created_at", desc=True)
            .execute()
        )

        accounts = []

        for row in (response.data or []):
            def value(field_name):
                return str(row.get(field_name) or "").strip()

            raw_is_divided = row.get("is_divided", False)
            is_divided = (
                raw_is_divided is True
                or str(raw_is_divided).strip().lower() in {"true", "1", "yes"}
            )

            def make_item(label, field_name):
                account_number = value(field_name)
                if not account_number:
                    return None
                return {
                    "label": label,
                    "number": account_number,
                }

            if is_divided:
                sections = [
                    {
                        "title": "حسابات الجنوب",
                        "items": [
                            make_item("يمني", "account_south_yemeni"),
                            make_item("سعودي", "account_south_saudi"),
                            make_item("دولار", "account_south_dollar"),
                        ],
                    },
                    {
                        "title": "حسابات الشمال",
                        "items": [
                            make_item("يمني", "account_north_yemeni"),
                            make_item("سعودي", "account_north_saudi"),
                            make_item("دولار", "account_north_dollar"),
                        ],
                    },
                ]
            else:
                sections = [
                    {
                        "title": "الحساب الموحد",
                        "items": [
                            make_item("يمني", "account_yemeni"),
                            make_item("سعودي", "account_saudi"),
                            make_item("دولار", "account_dollar"),
                        ],
                    },
                ]

            # حذف الحقول الفارغة حتى لا تظهر صفوف فارغة للمستخدم.
            sections = [
                {
                    "title": section["title"],
                    "items": [item for item in section["items"] if item],
                }
                for section in sections
            ]
            sections = [section for section in sections if section["items"]]

            # لا نعرض بطاقة ليس فيها أي رقم حساب.
            if not sections:
                continue

            accounts.append({
                "id": str(row.get("id") or ""),
                "provider_name": value("provider_name"),
                "account_holder_name": value("account_holder_name"),
                "is_divided": is_divided,
                "sections": sections,
            })

        return accounts

    except Exception as error:
        # لا نكسر الصفحة الرئيسية إذا حدث عطل مؤقت في Supabase.
        # سجّل الخطأ في سجلات الخادم لمراجعته.
        print(f"Financial support Supabase error: {error}")
        return []