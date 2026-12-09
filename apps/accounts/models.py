from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class AdminProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='admin_profile')
    email_verified = models.BooleanField(default=False)
    approved = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.user.username} (admin)"


class DirectorProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='director_profile')
    email_verified = models.BooleanField(default=False)
    approved = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.user.username} (director)"

    def clean(self):
        super().clean()
        if self.user_id and User.objects.using(self._state.db).filter(
            Q(is_staff=True) | Q(is_superuser=True), pk=self.user_id,
        ).exists():
            raise ValidationError({
                'user': 'Staff and superuser accounts cannot have a Director profile.',
            })

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)
