import typing_inspection.typing_objects
from typing_inspection import typing_objects
from django.db import models
import uuid

class RegistrationRequest(models.Model):
    """
    نموذج يمثل طلب التسجيل القادم من صفحة التسجيل للطلاب أو المعلمين.
    يتم حفظ البيانات هنا بشكل مبدئي حتى يقوم المدير بمراجعتها (قبول أو رفض).
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    full_name = models.TextField(verbose_name="الاسم الكامل")
    phone = models.TextField(null=True, verbose_name="رقم الهاتف")
    email = models.TextField(null=True, verbose_name="البريد الإلكتروني")
    gender = models.TextField(null=True, verbose_name="الجنس")
    role = models.TextField(null=True, verbose_name="الدور")
    pledge_file_url = models.TextField(null=True, blank=True, verbose_name="رابط صورة التعهد")
    status = models.TextField(verbose_name="الحالة")
    created_at = models.DateTimeField(verbose_name="تاريخ الإنشاء")
    HIFZ_LEVEL_CHOICES = [
        ("5", "5"),
        ("10", "10"),
        ("15", "15"),
        ("20", "20"),
        ("25", "25"),
        ("المصحف كامل", "المصحف كامل"),
        ("قراءات", "قراءات"),
        ("اجازه", "اجازه"),
        ("مبتدى", "مبتدى"),
    ]

    hifz_level = models.TextField(null=True, choices=HIFZ_LEVEL_CHOICES, verbose_name="مستوى الحفظ")
    can_cover_balance = models.BooleanField(null=True, verbose_name="تغطية الرصيد")
    age = models.IntegerField(null=True, blank=True, verbose_name="العمر")
    academic_qualification = models.TextField(null=True, blank=True, verbose_name="المؤهل العلمي")
    eligibility_proof = models.TextField(null=True, blank=True, verbose_name="إثبات الأهلية")
    specialization = models.TextField(null=True, blank=True, verbose_name="التخصص")
    batch_number = models.IntegerField(null=True, blank=True, verbose_name="رقم الدفعة")

    class Meta:
        db_table = "registration_requests"
        managed = False


class Profile(models.Model):
    """
    النموذج الأساسي للمستخدمين المقبولين في النظام.
    يحتوي على البيانات المشتركة بين الطالب والمعلم (الاسم، البريد، الرقم الأكاديمي، إلخ).
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    full_name = models.TextField()
    email = models.TextField()
    role = models.TextField()
    # pledge_file_url = models.TextField(null=True)
    academic_number = models.TextField()
    private_code = models.TextField()
    joined_at = models.DateTimeField(auto_now_add=True)
    gender = models.TextField(null=True)
    phone = models.TextField(null=True)
    age = models.IntegerField(null=True, blank=True)
    academic_qualification = models.TextField(null=True, blank=True)
    batch_number = models.IntegerField(null=True, blank=True)

    class Meta:
        db_table = "profiles"
        managed = False


class Student(models.Model):
    """
    نموذج تفاصيل الطالب. يرتبط بعلاقة واحد-لـ-واحد مع نموذج Profile.
    يخزن البيانات الخاصة بالطالب فقط (مثل مستوى الحفظ).
    """
    user = models.OneToOneField(
        Profile,
        on_delete=models.CASCADE,
        db_column="user_id",
        primary_key=True
    )
    hifz_level = models.TextField(null=True)

    class Meta:
        db_table = "students"
        managed = False


class Teacher(models.Model):
    """
    نموذج تفاصيل المعلم. يرتبط بعلاقة واحد-لـ-واحد مع نموذج Profile.
    يخزن البيانات الخاصة بالمعلم فقط (مثل القدرة على التغطية وإثبات الأهلية).
    """
    user = models.OneToOneField(
        Profile,
        on_delete=models.CASCADE,
        db_column="user_id",
        primary_key=True
    )
    can_cover_balance = models.BooleanField(null=True)
    eligibility_proof = models.TextField(null=True, blank=True)
    specialization = models.TextField(null=True, blank=True)

    class Meta:
        db_table = "teachers"
        managed = False


class SystemSetting(models.Model):
    """
    نموذج لتخزين إعدادات النظام التي يتم التحكم بها من الإدارة.
    """
    student_registration_enabled = models.BooleanField(default=True, verbose_name="تسجيل الطلاب مفعّل")
    batch_mode = models.CharField(
        max_length=20,
        choices=[('student', 'إدخال الطالب'), ('admin', 'إدخال الإدارة')],
        default='student',
        verbose_name="نظام الدفعة"
    )
    default_batch_number = models.IntegerField(default=1, verbose_name="رقم الدفعة الافتراضي")

    class Meta:
        verbose_name = "إعدادات النظام"
        verbose_name_plural = "إعدادات النظام"

    def __str__(self):
        return "إعدادات النظام (اضغط للتعديل)"

    @classmethod
    def get_settings(cls):
        try: return cls.objects.get(id=1)
        except cls.DoesNotExist: return cls.objects.get_or_create(id=1)[0]

class BatchSequence(models.Model):
    """
    تتبع آخر رقم أكاديمي لكل دفعة ودور.
    """
    batch_number = models.IntegerField(verbose_name="رقم الدفعة")
    role = models.CharField(max_length=20, verbose_name="الدور (student/teacher)")
    last_number = models.IntegerField(default=0, verbose_name="آخر رقم تسلسلي")

    class Meta:
        db_table = "batch_sequences"
        unique_together = ('batch_number', 'role')

class SystemStats(models.Model):
    """
    تخزين الإحصائيات العامة للنظام لتسريع الـ Dashboard.
    """
    total_students = models.IntegerField(default=0)
    total_teachers = models.IntegerField(default=0)
    pending_students = models.IntegerField(default=0)
    pending_teachers = models.IntegerField(default=0)
    
    # تفصيل ذكور/إناث للطلاب المقبولين
    male_students = models.IntegerField(default=0)
    female_students = models.IntegerField(default=0)
    
    # تفصيل ذكور/إناث للمتقدمين (طلاب)
    pending_male_students = models.IntegerField(default=0)
    pending_female_students = models.IntegerField(default=0)
    
    total_circles = models.IntegerField(default=0)
    active_chats = models.IntegerField(default=0)
    
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "system_stats"

    @classmethod
    def get_stats(cls):
        return cls.objects.get_or_create(id=1)[0]