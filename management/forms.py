from django import forms
from django.core.exceptions import ValidationError
from .models import RegistrationRequest, SystemSetting
from .phone_utils import normalize_phone
import re

class RegistrationRequestForm(forms.ModelForm):
    pledge_file = forms.ImageField(
        required=True, 
        label="رفع صورة التعهد",
        help_text="""
        التعهد يجب ان يكون بخط اليد
         فيه التزام بالاستمرار وعدم التوقف 
         او التخاذل في حفظ كتاب الله مع توقيع المتقدم 
        """,
        widget=forms.FileInput(attrs={"class": "form-control"})
    )
    eligibility_proof = forms.ImageField(
        required=True, 
        label="رفع إثبات الأهلية (شهادة حفظ القرآن)",
        help_text=" ملف اثبات الاهليه وهو شهادة تثبت انك حافظ لكتاب الله ",
        widget=forms.FileInput(attrs={"class": "form-control"})
    )

    CAN_COVER_CHOICES = [
        (True, "يمكن"),
        (False, "لا يمكن"),
    ]

    can_cover_balance = forms.TypedChoiceField(
        choices=CAN_COVER_CHOICES,
        coerce=lambda x: x == "True",
        widget=forms.RadioSelect,
        label="هل يمكنك تغطية الرصيد",
        required=True
    )

    def __init__(self, *args, **kwargs):
        role = kwargs.pop("role", None)
        settings = kwargs.pop("system_settings", None)
        super().__init__(*args, **kwargs)

        if not settings:
            settings = SystemSetting.get_settings()
        
        if role == "teacher":
            if "hifz_level" in self.fields:
                del self.fields["hifz_level"]
            self.fields["eligibility_proof"].required = True
            if "pledge_file" in self.fields:
                self.fields["pledge_file"].required = False
                self.fields["pledge_file"].label = "رفع صورة التعهد (اختياري)"

        if role == "student":
            if "can_cover_balance" in self.fields:
                del self.fields["can_cover_balance"]
            if "eligibility_proof" in self.fields:
                del self.fields["eligibility_proof"]
            if "specialization" in self.fields:
                del self.fields["specialization"]
            if "hifz_level" in self.fields:
                self.fields["hifz_level"].required = True
            if "pledge_file" in self.fields:
                self.fields["pledge_file"].required = True
            
        # منطق الدفعة للطلاب والمعلمين معاً
        if 'batch_number' in self.fields and settings.batch_mode == 'admin':
            self.fields['batch_number'].initial = settings.default_batch_number
            self.fields['batch_number'].widget.attrs['readonly'] = True
            self.fields['batch_number'].help_text = "تم تحديد الدفعة من قبل الإدارة"

    QUALIFICATION_CHOICES = [
        ("ابتدائي", "ابتدائي"),
        ("أساسي", "أساسي"),
        ("ثانوي", "ثانوي"),
        ("بكالوريوس", "بكالوريوس"),
        ("ماجستير", "ماجستير"),
        ("دكتور", "دكتور"),
    ]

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

    academic_qualification = forms.ChoiceField(
        choices=QUALIFICATION_CHOICES,
        widget=forms.Select(attrs={"class": "form-select"}),
        label="المؤهل العلمي",
        required=True
    )

    hifz_level = forms.ChoiceField(
        choices=HIFZ_LEVEL_CHOICES,
        widget=forms.Select(attrs={"class": "form-select"}),
        label="الفئة (مستوى الحفظ)",
        required=False
    )

    class Meta:
        model = RegistrationRequest
        fields = [
            "full_name",
            "email",
            "phone",
            "gender",
            "age",
            "academic_qualification",
            "hifz_level",
            "can_cover_balance",
            "specialization",
            "batch_number"
        ]

        widgets = {
            "full_name": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "أدخل الاسم الكامل",
                "autocomplete": "name"
            }),

            "email": forms.EmailInput(attrs={
                "class": "form-control",
                "placeholder": "example@email.com",
                "autocomplete": "email"
            }),

            "phone": forms.TextInput(attrs={
                "class": "form-control",
                "id": "phone",
                "placeholder": "رقم الهاتف",
                "autocomplete": "tel"
            }),

            "age": forms.NumberInput(attrs={
                "class": "form-control",
                "placeholder": "العمر",
                "min": "5",
                "autocomplete": "age"
            }),

            "gender": forms.RadioSelect(choices=[
                ("male", "ذكر"),
                ("female", "أنثى"),
            ]),

            "hifz_level": forms.Select(attrs={
                "class": "form-select",
                "autocomplete": "off"
            }),

            "can_cover_balance": forms.RadioSelect(), 
            "specialization": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "مثال: لغة عربية،  علوم اسلامية ...",
                "autocomplete": "off"
            }),
            "batch_number": forms.NumberInput(attrs={
                "class": "form-control",
                "placeholder": "رقم الدفعة",
                "autocomplete": "off"
            }),
        }

    # حقل خفي لمنع الروبوتات (Honeypot)
    confirm_email_field = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={"style": "display:none;", "autocomplete": "off"}),
        label=""
    )

    def clean_email(self):
        email = self.cleaned_data.get("email").strip().lower()
        if RegistrationRequest.objects.filter(email=email, status="pending").exists():
            raise ValidationError("يوجد طلب قيد المراجعة بهذا البريد.")
        return email

    def clean(self):
        cleaned_data = super().clean()
        # إذا تم ملء هذا الحقل، فهذا يعني أن المستخدم روبوت
        if cleaned_data.get("confirm_email_field"):
            raise ValidationError("Bot detected!")
        return cleaned_data

    def clean_phone(self):
        phone = self.cleaned_data.get("phone")
        if not re.match(r"^\+?\d{8,15}$", phone):
            raise ValidationError("رقم الهاتف غير صحيح. يجب أن يتكون من 9 أرقام على الأقل.")
        return normalize_phone(phone)

    def clean_pledge_file(self):
        file = self.cleaned_data.get("pledge_file")
        if file and file.size > 5 * 1024 * 1024:
            raise ValidationError("حجم الصورة يجب أن يكون أقل من 5MB")
        return file

    def clean_eligibility_proof(self):
        file = self.cleaned_data.get("eligibility_proof")
        if file and file.size > 5 * 1024 * 1024:
            raise ValidationError("حجم الملف يجب أن يكون أقل من 5MB")
        return file
       