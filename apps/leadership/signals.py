from functools import partial

from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from .models import LeadershipResource


def _delete_unreferenced_document(file_name):
    if not file_name:
        return

    if LeadershipResource.objects.filter(document=file_name).exists():
        return

    storage = LeadershipResource._meta.get_field('document').storage
    storage.delete(file_name)


@receiver(pre_save, sender=LeadershipResource)
def remember_replaced_document(sender, instance, **kwargs):
    previous_name = None
    if instance.pk:
        previous = sender.objects.filter(pk=instance.pk).values_list('document', flat=True).first()
        if previous and previous != instance.document.name:
            previous_name = previous
    instance._leadership_previous_document_name = previous_name


@receiver(post_save, sender=LeadershipResource)
def clean_replaced_document(sender, instance, **kwargs):
    previous_name = getattr(instance, '_leadership_previous_document_name', None)
    if previous_name:
        transaction.on_commit(partial(_delete_unreferenced_document, previous_name))
    instance._leadership_previous_document_name = None


@receiver(post_delete, sender=LeadershipResource)
def clean_deleted_document(sender, instance, **kwargs):
    document_name = instance.document.name
    if document_name:
        transaction.on_commit(partial(_delete_unreferenced_document, document_name))
