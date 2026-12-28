from django.core.management.base import BaseCommand
from management.models import Profile, RegistrationRequest
from management.phone_utils import normalize_phone


class Command(BaseCommand):
    help = "توحيد أرقام الهاتف في Profile و RegistrationRequest إلى صيغة دولية موحدة"

    def handle(self, *args, **options):
        profile_updated = 0
        for profile in Profile.objects.all().only("id", "phone"):
            normalized = normalize_phone(profile.phone)
            if normalized != (profile.phone or ""):
                profile.phone = normalized
                profile.save(update_fields=["phone"])
                profile_updated += 1

        req_updated = 0
        for req in RegistrationRequest.objects.all().only("id", "phone"):
            normalized = normalize_phone(req.phone)
            if normalized != (req.phone or ""):
                req.phone = normalized
                req.save(update_fields=["phone"])
                req_updated += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"تم تحديث أرقام الهاتف: Profile={profile_updated}, RegistrationRequest={req_updated}"
            )
        )

