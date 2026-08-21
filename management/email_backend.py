import json
import threading
import requests
from django.core.mail.backends.base import BaseEmailBackend
from django.conf import settings

class GoogleAppsScriptEmailBackend(BaseEmailBackend):
    def send_messages(self, email_messages):
        if not email_messages:
            return 0

        num_sent = 0
        for message in email_messages:
            if self._send(message):
                num_sent += 1
        return num_sent

    def _send(self, email_message):
        """A helper method that does the actual sending."""
        if not email_message.recipients():
            return False
            
        script_url = getattr(settings, 'GOOGLE_APPS_SCRIPT_URL', None)
        if not script_url:
            print("ERROR: GOOGLE_APPS_SCRIPT_URL is not set in settings!")
            return False

        # تحضير محتوى الرسالة
        subject = email_message.subject
        to_email = email_message.recipients()[0] # نأخذ أول مستلم
        text_body = email_message.body
        html_body = ""

        # استخراج الرسالة بصيغة HTML إذا كانت موجودة (مما يرسل بواسطة EmailMultiAlternatives)
        if hasattr(email_message, 'alternatives') and email_message.alternatives:
            for alt_content, alt_mimetype in email_message.alternatives:
                if alt_mimetype == 'text/html':
                    html_body = alt_content
                    break
        
        # إذا لم يكن هناك HTML، نستخدم النص العادي كـ HTML أيضا للحفاظ على التنسيق أحياناً
        if not html_body:
            html_body = text_body

        data = {
            "to": to_email,
            "subject": subject,
            "htmlBody": html_body,
            "textBody": text_body
        }

        # دالة الإرسال الفعلي التي ستعمل في الخلفية
        def send_async():
            try:
                headers = {'Content-Type': 'application/json'}
                response = requests.post(script_url, data=json.dumps(data), headers=headers, timeout=10)
                if response.status_code == 200:
                    result = response.json()
                    if result.get('status') != 'success':
                        print(f"Error from Google Apps Script: {result.get('message')}")
                else:
                    print(f"Failed to send email via GAS. Status code: {response.status_code}")
            except Exception as e:
                print(f"Background Email Error: {e}")

        # بدء عملية الإرسال في Thread مفصل كي لا يؤخر الاستجابة أبداً
        thread = threading.Thread(target=send_async)
        thread.daemon = True
        thread.start()

        return True
