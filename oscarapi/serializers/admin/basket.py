from rest_framework import serializers

from django.contrib.auth import get_user_model

from oscar.core.loading import get_model

from oscarapi.utils.loading import get_api_class

Basket = get_model("basket", "Basket")
User = get_user_model()
BasketSerializer = get_api_class("serializers.basket", "BasketSerializer")


class AdminBasketSerializer(BasketSerializer):
    url = serializers.HyperlinkedIdentityField(view_name="admin-basket-detail")
    owner = serializers.HyperlinkedRelatedField(
        view_name="user-detail",
        required=False,
        allow_null=True,
        queryset=User.objects.all(),
    )

    def validate_status(self, value):
        return value
