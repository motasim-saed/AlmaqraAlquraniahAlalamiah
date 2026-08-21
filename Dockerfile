# استخدام صورة بايثون الرسمية الخفيفة
FROM python:3.11-slim

# ضبط متغيرات البيئة لضمان عمل بايثون بشكل مستقر
ENV PYTHONDONTWRITEBYTECODE 1
ENV PYTHONUNBUFFERED 1

# تثبيت أدوات النظام اللازمة لربط قاعدة البيانات
RUN apt-get update && apt-get install -y \
    libpq-dev \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# تحديد مجلد العمل داخل الحاوية
WORKDIR /app

# نسخ ملف المكتبات وتثبيتها
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# نسخ كامل كود المشروع
COPY . .

# فتح المنفذ 8000 الخاص بجانجو
EXPOSE 8000

# تشغيل السيرفر باستخدام gunicorn (أكثر استقراراً للدوكر)
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "maqraa_core.wsgi:application"]
