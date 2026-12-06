from django.db import models
from django.db import models
from django.contrib.auth.models import User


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

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.user.is_staff or self.user.is_superuser:
            self.user.is_staff = False
            self.user.is_superuser = False
            self.user.save(update_fields=['is_staff', 'is_superuser'])
