"""متن‌های مشترک، فهرست رودخانه‌ها و نوع تخلف‌ها."""
RIVER_CHOICES = [
    ("کارون", "کارون"),
    ("اروند", "اروند"),
    ("اروند صغیر", "اروند صغیر"),
    ("بهمنشیر", "بهمنشیر"),
]

VIOLATION_CHOICES = [
    ("ساخت و ساز", "ساخت و ساز"),
    ("احداث حوضچه پرورش آبزیان", "احداث حوضچه پرورش آبزیان"),
    ("کشت در بستر سیلابی", "کشت در بستر سیلابی"),
    ("تسطیح اراضی بستر", "تسطیح اراضی بستر"),
    ("فعالیت غیر مجاز در بستر سیلابی", "فعالیت غیر مجاز در بستر سیلابی"),
    ("تصرف بستر و حریم رودخانه", "تصرف بستر و حریم رودخانه"),
]

# وضعیت‌های فیلد «آخرین وضعیت» اقدامات قضایی؛ همین ترتیب، اولویت آخرین وضعیت است
JUDICIAL_STATUS_LABELS = [
    "صدور اخطاریه",
    "ارجاع به حقوقی",
    "ارجاع به دادستان",
    "حکم دادستانی",
    "صورتجلسه کلانتری ابلاغ حکم قضایی",
    "ارجاع به دادسرا",
    "آزادسازی",
    "صورتجلسه کلانتری آزادسازی",
    "سایر",
]
JUDICIAL_STATUS_CHOICES = [(label, label) for label in JUDICIAL_STATUS_LABELS]
JUDICIAL_OTHER_LABEL = "سایر"

OTHER_VALUE = "__other__"
OTHER_LABEL = "سایر"

RIVER_FORM_CHOICES = RIVER_CHOICES + [(OTHER_VALUE, OTHER_LABEL)]
VIOLATION_FORM_CHOICES = VIOLATION_CHOICES + [(OTHER_VALUE, OTHER_LABEL)]

RIVER_NAMES = [name for name, _ in RIVER_CHOICES]
VIOLATION_NAMES = [name for name, _ in VIOLATION_CHOICES]

# موضوعات مجموعه تصاویر
IMAGE_SUBJECT_CHOICES = [
    ("ساخت و ساز", "ساخت و ساز"),
    ("احداث حوضچه پرورش آبزیان", "احداث حوضچه پرورش آبزیان"),
    ("کشت در بستر سیلابی", "کشت در بستر سیلابی"),
    ("تسطیح اراضی بستر", "تسطیح اراضی بستر"),
    ("فعالیت غیرمجاز در بستر سیلابی", "فعالیت غیرمجاز در بستر سیلابی"),
    ("تصرف بستر و حریم رودخانه", "تصرف بستر و حریم رودخانه"),
    ("تخریب سیل‌بند", "تخریب سیل‌بند"),
]
IMAGE_SUBJECT_NAMES = [name for name, _ in IMAGE_SUBJECT_CHOICES]
IMAGE_SUBJECT_FORM_CHOICES = IMAGE_SUBJECT_CHOICES + [(OTHER_VALUE, OTHER_LABEL)]

SAMIR_REGISTERED_CHOICES = [
    (True, "ثبت گردید"),
    (False, "ثبت نگردید"),
]


def resolve_choice(raw_value: str, other_value: str, *, standard: list[str]) -> str:
    """تشخیص مقدار نهایی فهرست؛ در حالت «سایر» متن دستی بازگردانده می‌شود."""
    value = (raw_value or "").strip()
    if value == OTHER_VALUE:
        return (other_value or "").strip()
    return value


def available_choices(standard: list[str], existing: list[str]) -> list[tuple[str, str]]:
    """ساخت گزینه‌های فهرست با لحاظ کردن مقادیر سفارشی ثبت‌شده در پایگاه داده."""
    values = list(standard)
    for item in existing:
        item = (item or "").strip()
        if item and item not in values:
            values.append(item)
    return [(item, item) for item in values]
