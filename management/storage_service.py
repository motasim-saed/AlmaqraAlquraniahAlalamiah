import uuid
from django.conf import settings
from supabase import create_client, ClientOptions

options = ClientOptions(postgrest_client_timeout=60, storage_client_timeout=120)

supabase = create_client(
    settings.SUPABASE_URL,
    settings.SUPABASE_SERVICE_ROLE_KEY,
    options=options
)


from io import BytesIO
from PIL import Image

def upload_pledge(file):
    # التأكد من أن المؤشر في بداية الملف لتفادى القراءة الفارغة
    file.seek(0)
    
    original_extension = file.name.split('.')[-1].lower()
    is_image = original_extension in ['jpg', 'jpeg', 'png', 'webp', 'heic']
    
    if is_image:
        extension = 'jpg'
        content_type = 'image/jpeg'
    elif original_extension == 'pdf':
        extension = 'pdf'
        content_type = getattr(file, 'content_type', 'application/pdf')
    else:
        extension = original_extension
        content_type = getattr(file, 'content_type', 'application/octet-stream')
        
    file_name = f"{uuid.uuid4()}.{extension}"
    file_bytes = None

    if is_image:
        try:
            img = Image.open(file)
            if img.mode in ("RGBA", "P"):
                img = img.convert("RGB")
            
            # تصغير أبعاد الصورة لتقليل الحجم
            img.thumbnail((1200, 1200))
            
            output_io = BytesIO()
            img.save(output_io, format='JPEG', optimize=True, quality=60)
            file_bytes = output_io.getvalue()
        except Exception as e:
            # في حال فشل الضغط، نرفع الملف كما هو بعد إرجاع المؤشر
            file.seek(0)
            file_bytes = file.read()
    else:
        file.seek(0) # ضمان البدء من الصفر
        file_bytes = file.read()

    import time
    
    # محاولة الرفع 3 مرات تحسباً لانقطاع الاتصال (WinError 10054)
    max_retries = 3
    last_exception = None
    
    for attempt in range(max_retries):
        try:
            supabase.storage.from_(settings.SUPABASE_STORAGE_BUCKET).upload(
                path=file_name,
                file=file_bytes,
                file_options={"content-type": content_type}
            )
            return file_name # إذا نجح الرفع نرجع اسم الملف
        except Exception as e:
            last_exception = e
            if attempt < max_retries - 1:
                time.sleep(2) # ننتظر ثانيتين قبل المحاولة التالية
                
    # إذا فشلت جميع المحاولات
    print(f"Error uploading to Supabase after {max_retries} attempts: {last_exception}")
    return None

def delete_pledge(file_name):
    try:
        # تجنب حذف الروابط الوهمية أو الملفات غير الموجودة
        if file_name and not file_name.startswith('http'):
            supabase.storage.from_(settings.SUPABASE_STORAGE_BUCKET).remove([file_name])
    except:
        pass

def get_signed_url(file_name):
    if not file_name or file_name.startswith('http'):
        return file_name

    try:
        # زيادة مدة الرابط إلى ساعة (3600 ثانية) لضمان فتحه بنجاح
        response = supabase.storage.from_(
            settings.SUPABASE_STORAGE_BUCKET
        ).create_signed_url(file_name, 3600)

        if isinstance(response, dict):
            return response.get("signedURL") or response.get("signed_url")
        return getattr(response, 'signed_url', None) or getattr(response, 'url', None)
    except:
        return None

def get_public_url(file_name):
    """
    توليد الرابط العام المباشر للملف (يفترض أن الباكت Public).
    """
    if not file_name or file_name.startswith('http'):
        return file_name
    
    try:
        # استخراج المعرف الفريد للمشروع من SUPABASE_URL
        # مثال: https://xyz.supabase.co -> xyz
        project_ref = settings.SUPABASE_URL.split('//')[1].split('.')[0]
        bucket = settings.SUPABASE_STORAGE_BUCKET
        return f"https://{project_ref}.supabase.co/storage/v1/object/public/{bucket}/{file_name}"
    except:
        return None
