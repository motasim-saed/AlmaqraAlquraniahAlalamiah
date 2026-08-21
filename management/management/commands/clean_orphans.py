from django.core.management.base import BaseCommand
from management.storage_service import supabase
from management.models import Profile

class Command(BaseCommand):
    help = 'تنظيف الحسابات اليتيمة والمعطوبة للمختبرين لضمان مزامنة البيانات مع Supabase'

    def handle(self, *args, **options):
        self.stdout.write(self.style.NOTICE('بدء فحص الحسابات اليتيمة...'))
        
        # جلب بروفايلات المختبرين
        profiles = Profile.objects.filter(role="examiner")
        
        # جلب جميع مستخدمي Auth من Supabase
        try:
            res = supabase.auth.admin.list_users()
            auth_users = getattr(res, 'users', []) or getattr(res, 'data', [])
            auth_ids = [getattr(u, 'id', None) or (u.get('id') if isinstance(u, dict) else None) for u in auth_users]
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'خطأ في الاتصال بـ Supabase: {e}'))
            return

        for p in profiles:
            if str(p.id) not in auth_ids:
                self.stdout.write(self.style.WARNING(f"وجد حساب يتيم: {p.email} (ID: {p.id})"))
                
                # التأكد من وجود اختبارات مرتبطة
                try:
                    exams_res = supabase.table("final_exams").select("id").eq("examiner_id", str(p.id)).execute()
                    exams = getattr(exams_res, 'data', [])
                except Exception:
                    exams = []
                
                if not exams:
                    self.stdout.write(self.style.NOTICE(f"لا توجد اختبارات لهذا الحساب. جارٍ حذفه للسماح بإعادة إنشائه..."))
                    p.delete()
                else:
                    self.stdout.write(self.style.ERROR(f"توجد اختبارات مرتبطة بهذا الحساب! تم تغيير البريد لمنع التضارب."))
                    p.email = f"corrupted_{p.id}@alquraan.com"
                    p.save()

        self.stdout.write(self.style.SUCCESS('تم الانتهاء من عملية التنظيف بنجاح.'))
