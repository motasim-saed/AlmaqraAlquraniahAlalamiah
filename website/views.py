from django.shortcuts import render, redirect
from django.contrib import messages
from django.utils import timezone
from django.conf import settings
from management.storage_service import supabase


from management.forms import RegistrationRequestForm
from management.models import Profile, RegistrationRequest, SystemSetting
from management.storage_service import upload_pledge

def home(request):
    context = {
        "applicants_count": 200,
        "students_count": 26498,
        "teachers_count": 2956,
    }

    return render(request, "website/home.html", context)

def financial_support(request):
    support_accounts = get_financial_support_accounts()

    return render(request, "website/support.html", {
        "support_accounts": support_accounts,
    })


def register(request, role):
    """
    يعالج عملية التسجيل لكل من الطلاب والمعلمين.
    عند النجاح، يتم التحويل للصفحة الرئيسية.
    """
    if role not in ["student", "teacher"]:
        return redirect("home")

    settings = SystemSetting.get_settings()
    registration_enabled = True
    if role == "student" and not settings.student_registration_enabled:
        registration_enabled = False

    if request.method == "POST" and registration_enabled:
        form = RegistrationRequestForm(request.POST, request.FILES, role=role, system_settings=settings)
        if form.is_valid():
            obj = form.save(commit=False)

            obj.email = obj.email.strip().lower()
            # منع تكرار البريد
            if Profile.objects.filter(email=obj.email).exists() or RegistrationRequest.objects.filter(email=obj.email).exists():
                form.add_error("email", "هذا البريد مسجل مسبقاً في النظام.")
            else:
                obj.role = role
                obj.status = "pending"
                obj.created_at = timezone.now()

                if role == "student":
                    obj.can_cover_balance = None
                else:
                    obj.hifz_level = None

                # رفع الملفات
                if request.FILES.get("pledge_file"):
                    obj.pledge_file_url = upload_pledge(request.FILES["pledge_file"])
                
                if role == "teacher" and request.FILES.get("eligibility_proof"):
                    obj.eligibility_proof = upload_pledge(request.FILES["eligibility_proof"])
                
                obj.save()

                messages.success(request, "تم إرسال طلبك بنجاح! سيتم مراجعته وإرسال بيانات الدخول لبريدك الإلكتروني قريباً.")
                # 🔥 التحويل للصفحة الرئيسية بعد النجاح كما طلبت
                return redirect("home")
        else:
            print("FORM ERRORS:", form.errors)
    else:
         form = RegistrationRequestForm(role=role, system_settings=settings)

    return render(request, "registration/register.html", {
        "form": form,
        "role": role,
        "registration_enabled": registration_enabled
    })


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