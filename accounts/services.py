from django.contrib.auth import get_user_model
from django.db import transaction

from .models import Address

User = get_user_model()


def _promote_oldest_address(user, exclude_address_id=None):
    addresses = Address.objects.filter(user=user)
    if exclude_address_id is not None:
        addresses = addresses.exclude(pk=exclude_address_id)
    address = addresses.order_by("created_at", "pk").first()
    if address:
        address.is_default = True
        address.save(update_fields=("is_default", "updated_at"))


@transaction.atomic
def save_address(form, user):
    User.objects.select_for_update().get(pk=user.pk)
    address_id = form.instance.pk
    was_default = Address.objects.filter(
        pk=address_id,
        user=user,
        is_default=True,
    ).exists()

    address = form.save(commit=False)
    address.user = user
    other_addresses = Address.objects.filter(user=user).exclude(pk=address.pk)
    is_first_address = not other_addresses.exists()

    if address.is_default or is_first_address:
        other_addresses.filter(is_default=True).update(is_default=False)
        address.is_default = True
    elif was_default:
        address.is_default = False

    address.save()
    if was_default and not address.is_default:
        _promote_oldest_address(user, exclude_address_id=address.pk)
    return address


@transaction.atomic
def delete_address(address, user):
    User.objects.select_for_update().get(pk=user.pk)
    address = Address.objects.get(pk=address.pk, user=user)
    was_default = address.is_default
    address.delete()
    if was_default:
        _promote_oldest_address(user)
