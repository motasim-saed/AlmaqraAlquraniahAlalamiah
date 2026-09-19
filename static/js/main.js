document.addEventListener("DOMContentLoaded", function () {

    // ── 1. العدادات التنازلية / التصاعدية ──
    const counters = document.querySelectorAll(".counter");
    counters.forEach(counter => {
        const updateCounter = () => {
            const target = +counter.getAttribute("data-target");
            const count = +counter.innerText;
            const speed = 200;
            const increment = target / speed;

            if (count < target) {
                counter.innerText = Math.ceil(count + increment);
                setTimeout(updateCounter, 10);
            } else {
                counter.innerText = target;
            }
        };
        updateCounter();
    });

    // ── 2. تهيئة حقل رقم الهاتف ومعالجة إرسال النموذج ──
    const phoneInput = document.querySelector("#phone");
    let iti = null;

    if (phoneInput && typeof window.intlTelInput !== "undefined") {
        iti = window.intlTelInput(phoneInput, {
            initialCountry: "ye",
            separateDialCode: true,
            preferredCountries: ["ye", "sa", "ae", "eg", "kw", "qa", "bh", "om", "jo", "ly", "tn", "ma"],
            utilsScript: "https://cdn.jsdelivr.net/npm/intl-tel-input@21.0.1/build/js/utils.js",
        });
    }

    const form = document.querySelector("form");
    if (form) {
        form.addEventListener("submit", function () {
            // دمج مفتاح الدولة مع الرقم عند الإرسال
            if (iti && phoneInput) {
                phoneInput.value = iti.getNumber();
            }

            // إظهار شاشة الانتظار والتحميل
            const overlay = document.getElementById("loading-overlay");
            if (overlay) {
                overlay.classList.add("active");
            }

            // تعطيل زر الإرسال لمنع التكرار
            const submitBtn = form.querySelector('button[type="submit"]');
            if (submitBtn) {
                submitBtn.disabled = true;
                submitBtn.style.cursor = "not-allowed";
            }
        });
    }

    // ── 3. تهيئة معاينة الملفات المرفوعة ──
    initFileUploadPreviews();
});

// ── الاستماع للتغيير في حقول رفع الملفات ──
document.addEventListener('change', function (e) {
    if (e.target && e.target.matches('input[type="file"]')) {
        handleFilePreview(e.target);
    }
});

function initFileUploadPreviews() {
    const fileInputs = document.querySelectorAll('input[type="file"]');
    fileInputs.forEach(input => {
        if (input.files && input.files.length > 0) {
            handleFilePreview(input);
        }
    });
}

function handleFilePreview(input) {
    const parent = input.closest('.mb-4, .mb-3, .form-group') || input.parentElement;
    let helpText = parent.querySelector('.form-text');
    let existingCard = parent.querySelector('.file-details-card');

    if (!input.files || input.files.length === 0) {
        if (existingCard) existingCard.remove();
        return;
    }

    const file = input.files[0];
    const fileName = file.name;
    const fileSizeFormatted = formatFileSize(file.size);
    const fileTypeFormatted = getFileTypeFormatted(file);
    const isOverSize = file.size > 5 * 1024 * 1024; // الحد الأقصى 5 ميجابايت

    // اختيار أيقونة مناسبة حسب نوع الملف
    let iconClass = 'fa-file-lines';
    const mime = file.type.toLowerCase();
    const ext = fileName.split('.').pop().toLowerCase();

    if (mime.startsWith('image/') || ['jpg', 'jpeg', 'png', 'gif', 'webp', 'svg'].includes(ext)) {
        iconClass = 'fa-file-image';
    } else if (mime === 'application/pdf' || ext === 'pdf') {
        iconClass = 'fa-file-pdf';
    } else if (mime.includes('word') || ['doc', 'docx'].includes(ext)) {
        iconClass = 'fa-file-word';
    }

    const cardHtml = `
        <div class="file-details-card ${isOverSize ? 'has-error' : ''}">
            <div class="d-flex align-items-center justify-content-between gap-2">
                <div class="d-flex align-items-center gap-3">
                    <div class="file-icon-wrapper">
                        <i class="fa-solid ${isOverSize ? 'fa-triangle-exclamation text-danger' : iconClass}"></i>
                    </div>
                    <div>
                        <div class="file-name">${escapeHtml(fileName)}</div>
                        <div class="file-meta">
                            <span class="file-meta-item">
                                <i class="fa-solid fa-tag me-1"></i>
                                <span>نوع الملف:</span>
                                <strong>${escapeHtml(fileTypeFormatted)}</strong>
                            </span>
                            <span class="file-meta-item ms-3">
                                <i class="fa-solid fa-weight-hanging me-1"></i>
                                <span>حجم الملف:</span>
                                <strong>${fileSizeFormatted}</strong>
                            </span>
                        </div>
                        ${isOverSize ? `<div class="text-danger small mt-1 fw-bold"><i class="fa-solid fa-circle-exclamation me-1"></i>تنبيه: حجم الملف يتجاوز الحد المسموح به (5 ميجابايت)</div>` : ''}
                    </div>
                </div>
                <button type="button" class="btn-remove-file" title="إزالة الملف">
                    <i class="fa-solid fa-xmark"></i>
                </button>
            </div>
        </div>
    `;

    if (existingCard) {
        existingCard.outerHTML = cardHtml;
    } else {
        if (helpText) {
            helpText.insertAdjacentHTML('afterend', cardHtml);
        } else {
            input.insertAdjacentHTML('afterend', cardHtml);
        }
    }

    const newCard = parent.querySelector('.file-details-card');
    if (newCard) {
        const removeBtn = newCard.querySelector('.btn-remove-file');
        if (removeBtn) {
            removeBtn.addEventListener('click', function () {
                input.value = '';
                newCard.remove();
                input.dispatchEvent(new Event('change', { bubbles: true }));
            });
        }
    }
}

function formatFileSize(bytes) {
    if (bytes === 0) return '0 بايت';
    const k = 1024;
    const sizes = ['بايت', 'كيلوبايت', 'ميجابايت', 'جيجابايت'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    const formatted = parseFloat((bytes / Math.pow(k, i)).toFixed(2));
    const mbValue = (bytes / (1024 * 1024)).toFixed(2);

    if (i >= 2) {
        return `${formatted} ${sizes[i]}`;
    } else {
        return `${formatted} ${sizes[i]} (${mbValue} MB)`;
    }
}

function getFileTypeFormatted(file) {
    if (!file) return 'غير معروف';
    const ext = file.name.split('.').pop().toUpperCase();
    const mime = file.type.toLowerCase();

    if (mime.startsWith('image/')) {
        return `صورة (${ext || mime.replace('image/', '').toUpperCase()})`;
    } else if (mime === 'application/pdf' || ext === 'PDF') {
        return 'مستند (PDF)';
    } else if (mime.includes('word') || ext === 'DOC' || ext === 'DOCX') {
        return `مستند وورد (${ext})`;
    } else if (ext) {
        return ext;
    }
    return file.type || 'غير معروف';
}

function escapeHtml(str) {
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}