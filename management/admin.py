from django.contrib import admin, messages
from django import forms
from .models import RegistrationRequest, Profile, SystemSetting, Student, Teacher

@admin.register(RegistrationRequest)
class RegistrationRequestAdmin(admin.ModelAdmin):
    list_display = ('full_name', 'email', 'role', 'status', 'created_at')
    list_filter = ('role', 'status')
    search_fields = ('full_name', 'email')

@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ('full_name', 'email', 'role', 'academic_number')
    search_fields = ('full_name', 'email', 'academic_number')

from django.http import HttpResponseRedirect
from django.urls import reverse

def response_add(self, request, obj, post_url_continue=None):
        msg = "تم إنشاء الإعدادات بنجاح."
        self.message_user(request, msg, messages.SUCCESS)
        return HttpResponseRedirect(reverse('admin:%s_%s_change' % (self.model._meta.app_label, self.model._meta.model_name), args=[obj.id]))

# ملاحظة: تم حذف تسجيل SystemSetting من هنا لنقل التحكم بالكامل إلى تطبيق المشرف (Flutter)
# عبر الـ API المخصص لذلك في views.py

admin.site.register(Student)
admin.site.register(Teacher)
