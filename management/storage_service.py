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
from pillow_heif import register_heif_opener

register_heif_opener()

MAX_UPLOAD_SIZE = 5 * 1024 * 1024  # 5 MB
ALLOWED_IMAGE_EXTENSIONS = {'jpg', 'jpeg', 'png', 'webp', 'heic'}
ALLOWED_EXTENSIONS = ALLOWED_IMAGE_EXTENSIONS | {'pdf'}


def validate_image_file(file):
    if not file:
        raise ValueError("الملف يجب أن يكون صورة بأقل من ٥ ميغابايت")

    size = getattr(file, 'size', None)
    if size is None:
        file.seek(0, 2)
        size = file.tell()
        file.seek(0)

    if size > MAX_UPLOAD_SIZE:
        raise ValueError("الملف يجب أن يكون صورة بأقل من ٥ ميغابايت")

    name = getattr(file, 'name', '') or ''
    ext = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError("الملف يجب أن يكون صورة بأقل من ٥ ميغابايت")

    if ext in ALLOWED_IMAGE_EXTENSIONS:
        file.seek(0)
        try:
            with Image.open(file) as img:
                img.verify()
        except Exception:
            raise ValueError("الملف يجب أن يكون صورة بأقل من ٥ ميغابايت")
        finally:
            file.seek(0)
    else:
        file.seek(0)


def upload_pledge(file):
    # التحقق من الحجم والنوع وصحة الصورة قبل أي معالجة أو رفع
    validate_image_file(file)

    # التأكد من أن المؤشر في بداية الملف لتفادى القراءة الفارغة
    file.seek(0)

    name = getattr(file, 'name', '') or ''
    ext = name.rsplit('.', 1)[-1].lower() if '.' in name else ''

    if ext == 'pdf':
        extension = 'pdf'
        content_type = 'application/pdf'
        file_name = f"{uuid.uuid4()}.{extension}"
        file_bytes = file.read()
    else:
        extension = 'jpg'
        content_type = 'image/jpeg'
        file_name = f"{uuid.uuid4()}.{extension}"
        try:
            img = Image.open(file)
            if img.mode in ("RGBA", "P"):
                img = img.convert("RGB")

            # تصغير أبعاد الصورة لتقليل الحجم
            img.thumbnail((1200, 1200))

            output_io = BytesIO()
            img.save(output_io, format='JPEG', optimize=True, quality=60)
            file_bytes = output_io.getvalue()
        except Exception as exc:
            raise ValueError("تعذر معالجة الصورة") from exc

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

def get_signed_url(file_name, expires_in=600):
    if not file_name or file_name.startswith('http'):
        return file_name

    try:
        response = supabase.storage.from_(
            settings.SUPABASE_STORAGE_BUCKET
        ).create_signed_url(file_name, expires_in)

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
