from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.accounts'

    def ready(self):
        from django.db.models.signals import post_save
        from django.contrib.auth.models import User
        from django.dispatch import receiver

        @receiver(post_save, sender=User)
        def enforce_director_flags(sender, instance, **kwargs):
            if hasattr(instance, 'director_profile'):
                if instance.is_staff or instance.is_superuser:
                    instance.is_staff = False
                    instance.is_superuser = False
                    User.objects.filter(pk=instance.pk).update(
                        is_staff=False,
                        is_superuser=False,
                    )
