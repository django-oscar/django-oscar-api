from unittest import mock
import decimal
import datetime
import json
import tempfile
import shutil

from copy import deepcopy
from os.path import dirname, join
from unittest import skipIf
from urllib.error import HTTPError

from django.conf import settings
from django.urls import reverse
from django.test import TestCase, RequestFactory, override_settings
from django.utils.timezone import make_aware

from oscar import VERSION as OSCAR_VERSION
from oscar.core.loading import get_model
from oscar.test.factories import ProductFactory

from rest_framework import exceptions

from oscarapi.utils.deprecations import RemovedInFutureRelease
from oscarapi.utils.exists import find_existing_attribute_option_group
from oscarapi.tests.utils import APITest
from oscarapi.serializers.fields import CategoryField
from oscarapi.serializers.product import (
    ProductLinkSerializer,
    ProductAttributeValueSerializer,
)
from oscarapi.serializers.admin.partner import AdminStockRecordSerializer
from oscarapi.serializers.admin.product import AdminProductSerializer
from oscarapi.serializers.product import AttributeOptionGroupSerializer

Product = get_model("catalogue", "Product")
ProductClass = get_model("catalogue", "ProductClass")
ProductAttributeValue = get_model("catalogue", "ProductAttributeValue")
Category = get_model("catalogue", "Category")
Option = get_model("catalogue", "Option")
AttributeOptionGroup = get_model("catalogue", "AttributeOptionGroup")
StockRecord = get_model("partner", "StockRecord")


class ProductListDetailSerializer(ProductLinkSerializer):
    "subclass of ProductLinkSerializer to demonstrate showing details in listview"

    class Meta(ProductLinkSerializer.Meta):
        fields = (
            "url",
            "id",
            "title",
            "structure",
            "description",
            "date_created",
            "date_updated",
            "recommended_products",
            "attributes",
            "categories",
            "product_class",
            "stockrecords",
            "images",
            "price",
            "availability",
            "options",
            "children",
        )


class ProductTest(APITest):
    fixtures = [
        "product",
        "productcategory",
        "productattribute",
        "productclass",
        "productattributevalue",
        "category",
        "attributeoptiongroup",
        "attributeoption",
        "stockrecord",
        "partner",
    ]

    def test_product_list(self):
        "Check if we get a list of products with the default attributes"
        self.response = self.get("product-list")
        self.response.assertStatusEqual(200)
        # we should have four products
        self.assertEqual(len(self.response.body), 5)
        # default we have 3 fields
        product = self.response.body[0]
        default_fields = ["id", "url"]
        for field in default_fields:
            self.assertIn(field, product)

    def test_product_list_filter(self):
        standalone_products_url = "%s?structure=standalone" % reverse("product-list")
        self.response = self.get(standalone_products_url)
        self.response.assertStatusEqual(200)
        self.assertEqual(len(self.response.body), 3)

        parent_products_url = "%s?structure=parent" % reverse("product-list")
        self.response = self.get(parent_products_url)
        self.response.assertStatusEqual(200)
        self.assertEqual(len(self.response.body), 1)

        child_products_url = "%s?structure=child" % reverse("product-list")
        self.response = self.get(child_products_url)
        self.response.assertStatusEqual(200)
        self.assertEqual(len(self.response.body), 1)

        koe_products_url = "%s?structure=koe" % reverse("product-list")
        self.response = self.get(koe_products_url)
        self.response.assertStatusEqual(200)
        self.assertEqual(len(self.response.body), 0)

    @mock.patch("oscarapi.views.product.ProductList.get_serializer_class")
    def test_productlist_detail(self, get_serializer_class):
        "The product list should be able to render the same information as the detail page"
        # setup mocks
        get_serializer_class.return_value = ProductListDetailSerializer

        # define fields to check
        product_detail_fields = (
            "url",
            "id",
            "title",
            "structure",
            "description",
            "date_created",
            "date_updated",
            "recommended_products",
            "attributes",
            "categories",
            "product_class",
            "stockrecords",
            "images",
            "price",
            "availability",
            "options",
            "children",
        )

        # fetch data
        parent_products_url = "%s?structure=parent" % reverse("product-list")
        self.response = self.get(parent_products_url)

        # make assertions
        get_serializer_class.assert_called_once_with()
        self.response.assertStatusEqual(200)
        self.assertEqual(len(self.response.body), 1)

        # load product data
        products = self.response.json()
        product_with_children = products[0]

        self.assertEqual(
            product_with_children["structure"],
            "parent",
            "since we filtered on structure=parent the list should contain items with structure=parent",
        )
        # verify all the fields are rendered in the list view
        for field in product_detail_fields:
            self.assertIn(field, product_with_children)

        children = product_with_children["children"]
        self.assertEqual(len(children), 1, "There should be 1 child")
        child = children[0]

        self.assertEqual(
            child["structure"], "child", "the child should have structure=child"
        )
        self.assertNotEqual(product_with_children["id"], child["id"])
        self.assertNotEqual(product_with_children["structure"], child["structure"])
        self.assertNotIn(
            "description", child, "child should not have a description by default"
        )
        self.assertNotIn("images", child, "child should not have images by default")

    def test_product_detail(self):
        "Check product details"
        self.response = self.get(reverse("product-detail", args=(1,)))
        self.response.assertStatusEqual(200)
        default_fields = (
            "url",
            "id",
            "title",
            "structure",
            "description",
            "date_created",
            "date_updated",
            "recommended_products",
            "attributes",
            "categories",
            "product_class",
            "images",
            "price",
            "availability",
            "options",
            "children",
        )
        for field in default_fields:
            self.assertIn(field, self.response.body)

        self.response.assertValueEqual("title", "Oscar T-shirt")

    def test_product_attribute_entity(self):
        "Entity attribute type should be supported by means of json method"
        self.response = self.get(reverse("product-detail", args=(4,)))
        self.response.assertStatusEqual(200)

        self.response.assertValueEqual("title", "Entity product")

        attributes = self.response.json()["attributes"]
        attributes_by_name = {a["name"]: a["value"] for a in attributes}

        self.assertIsInstance(attributes_by_name["entity"], str)
        self.assertEqual(
            attributes_by_name["entity"],
            "<User: admin> has no json method, can not convert to json",
        )

    def test_product_attributes(self):
        "All oscar attribute types should be supported except entity"
        self.response = self.get(reverse("product-detail", args=(3,)))
        self.response.assertStatusEqual(200)

        self.response.assertValueEqual("title", "lots of attributes")

        attributes = self.response.json()["attributes"]
        attributes_by_name = {a["name"]: a["value"] for a in attributes}

        # check all the attributes and their types.
        self.assertIsInstance(attributes_by_name["boolean"], bool)
        self.assertEqual(attributes_by_name["boolean"], True)
        self.assertIsInstance(attributes_by_name["date"], str)
        self.assertEqual(attributes_by_name["date"], "2018-01-02")
        self.assertIsInstance(attributes_by_name["datetime"], str)
        self.assertEqual(attributes_by_name["datetime"], "2018-01-02T10:45:00Z")
        self.assertIsInstance(attributes_by_name["file"], str)
        self.assertEqual(
            attributes_by_name["file"],
            "http://testserver/media/images/products/2018/01/sony-xa50ES.pdf",
        )
        self.assertIsInstance(attributes_by_name["float"], float)
        self.assertEqual(attributes_by_name["float"], 3.2)
        self.assertIsInstance(attributes_by_name["html"], str)
        self.assertEqual(
            attributes_by_name["html"], "<p>I <strong>am</strong> a test</p>"
        )
        self.assertIsInstance(attributes_by_name["image"], str)
        self.assertEqual(
            attributes_by_name["image"],
            "http://testserver/media/images/products/2018/01/IMG_3777.JPG",
        )
        self.assertIsInstance(attributes_by_name["integer"], int)
        self.assertEqual(attributes_by_name["integer"], 7)
        self.assertIsInstance(attributes_by_name["multioption"], list)
        self.assertEqual(attributes_by_name["multioption"], ["Small", "Large"])
        self.assertIsInstance(attributes_by_name["option"], str)
        self.assertEqual(attributes_by_name["option"], "Small")

    def test_product_price(self):
        "See if we get the price information"
        self.response = self.get(reverse("product-price", args=(1,)))
        self.response.assertStatusEqual(200)
        self.assertIn("excl_tax", self.response.body)

        self.response = self.get(reverse("product-price", args=(999999,)))
        self.response.assertStatusEqual(404)

    def test_product_availability(self):
        "See if we get the availability information"
        self.response = self.get(reverse("product-availability", args=(1,)))
        self.response.assertStatusEqual(200)
        self.assertIn("num_available", self.response.body)

        self.response = self.get(reverse("product-availability", args=(999999,)))
        self.response.assertStatusEqual(404)


class _ProductSerializerTest(TestCase):
    fixtures = [
        "product",
        "productcategory",
        "productattribute",
        "productclass",
        "productattributevalue",
        "category",
        "attributeoptiongroup",
        "attributeoption",
        "stockrecord",
        "partner",
        "productimage",
    ]

    def setUp(self):
        super(_ProductSerializerTest, self).setUp()
        self.factory = RequestFactory()

    def assertErrorStartsWith(self, ser, name, errorstring):
        self.assertTrue(
            ser.errors[name][0].startswith(errorstring),
            "Error '%s' does not start with '%s" % (ser.errors[name][0], errorstring),
        )


@skipIf(settings.OSCARAPI_BLOCK_ADMIN_API_ACCESS, "Admin API is not enabled")
class AdminStockRecordSerializerTest(_ProductSerializerTest):
    def test_stockrecord_save(self):
        "The AdminStockRecordSerializer should be able to save stuff"
        ser = AdminStockRecordSerializer(
            data={
                "product": 1,
                "partner": "http://testserver/api/admin/partners/1/",
                "partner_sku": "henk",
                "price_currency": "EUR",
                "price": 20,
                "num_in_stock": 34,
                "low_stock_threshold": 4,
            }
        )
        self.assertTrue(ser.is_valid(), "There where errors %s" % ser.errors)

        obj = ser.save()
        self.assertEqual(obj.product.get_title(), "Oscar T-shirt")
        self.assertEqual(obj.partner.name, "Book partner")
        self.assertEqual(obj.price_currency, "EUR")
        self.assertEqual(obj.price, decimal.Decimal("20.00"))
        self.assertEqual(obj.num_in_stock, 34)
        self.assertEqual(obj.low_stock_threshold, 4)
        self.assertEqual(obj.num_allocated, None)


class ProductAttributeValueSerializerTest(_ProductSerializerTest):
    def test_productattributevalueserializer_error(self):
        "If attributes do not exist on the product class a tidy error should explain"
        ser = ProductAttributeValueSerializer(
            data={"name": "zult", "code": "zult", "value": "hoolahoop", "product": 1}
        )

        self.assertFalse(
            ser.is_valid(),
            "There should be an error because there is no attribute named zult",
        )
        self.assertEqual(
            ser.errors["value"],
            [
                "No attribute exist with code=zult, please define it in "
                "the product_class first."
            ],
        )

    def test_productattributevalueserializer_option(self):
        p = Product.objects.get(pk=1)
        self.assertEqual(str(p.attr.size), "Small")
        ser = ProductAttributeValueSerializer(
            data={"name": "Size", "code": "size", "value": "Large", "product": 1}
        )
        self.assertTrue(ser.is_valid(), str(ser.errors))
        obj = ser.save()
        self.assertEqual(str(obj.value), "Large")

        p = Product.objects.get(pk=p.pk)
        self.assertEqual(str(p.attr.size), "Large")

    def test_productattributevalueserializer_option_error(self):
        p = Product.objects.get(pk=1)
        self.assertEqual(str(p.attr.size), "Small")
        ser = ProductAttributeValueSerializer(
            data={"name": "Size", "code": "size", "value": "LUL", "product": 1}
        )
        self.assertFalse(ser.is_valid(), "This should not validate")
        self.assertDictEqual(
            ser.errors, {"value": ["size: Option LUL does not exist."]}
        )

        ser = ProductAttributeValueSerializer(
            data={"name": "Size", "code": "size", "value": None, "product": 1}
        )
        self.assertFalse(ser.is_valid(), "This should not validate")
        self.assertDictEqual(ser.errors, {"value": ["Attribute size is required."]})

    def test_productattributevalueserializer_text(self):
        p = Product.objects.get(pk=3)
        self.assertEqual(p.attr.text, "I am some kind of text")
        ser = ProductAttributeValueSerializer(
            data={
                "name": "Text",
                "code": "text",
                "value": "Donec placerat. Nullam nibh dolor.",
                "product": 3,
            }
        )
        self.assertTrue(ser.is_valid(), str(ser.errors))
        obj = ser.save()
        self.assertEqual(obj.value, "Donec placerat. Nullam nibh dolor.")

        p = Product.objects.get(pk=p.pk)
        self.assertEqual(p.attr.text, "Donec placerat. Nullam nibh dolor.")

    def test_productattributevalueserializer_text_error(self):
        p = Product.objects.get(pk=3)
        self.assertEqual(p.attr.text, "I am some kind of text")
        ser = ProductAttributeValueSerializer(
            data={"name": "Text", "code": "text", "value": 4, "product": 3}
        )
        self.assertFalse(ser.is_valid(), "This should fail")

        ser = ProductAttributeValueSerializer(
            data={"name": "Text", "code": "text", "value": None, "product": 3}
        )
        self.assertFalse(ser.is_valid(), "This should fail")
        self.assertDictEqual(ser.errors, {"value": ["Attribute text is required."]})

    def test_productattributevalueserializer_integer(self):
        p = Product.objects.get(pk=3)
        self.assertEqual(p.attr.integer, 7)

        ser = ProductAttributeValueSerializer(
            data={"name": "Integer", "code": "integer", "value": 4, "product": 3}
        )
        self.assertTrue(ser.is_valid(), str(ser.errors))
        obj = ser.save()
        self.assertEqual(obj.value, 4)

        p = Product.objects.get(pk=p.pk)
        self.assertEqual(p.attr.integer, 4)

        ser = ProductAttributeValueSerializer(
            data={"name": "Integer", "code": "integer", "value": "34", "product": 3}
        )
        self.assertTrue(
            ser.is_valid(),
            "Even if the type is wrong, it should still validate because its an integer",
        )
        obj = ser.save()
        self.assertEqual(obj.value, 34)

    def test_productattributevalueserializer_integer_error(self):
        p = Product.objects.get(pk=3)
        self.assertEqual(p.attr.integer, 7)

        ser = ProductAttributeValueSerializer(
            data={"name": "Integer", "code": "integer", "value": "zult", "product": 3}
        )
        self.assertFalse(ser.is_valid(), "This should not validate")
        self.assertDictEqual(
            ser.errors,
            {"value": ["Error assigning `zult` to integer, Must be an integer."]},
        )

        ser = ProductAttributeValueSerializer(
            data={"name": "Integer", "code": "integer", "value": None, "product": 3}
        )
        self.assertFalse(ser.is_valid(), "This should not validate")
        self.assertDictEqual(ser.errors, {"value": ["Attribute integer is required."]})

    def test_productattributevalueserializer_boolean(self):
        p = Product.objects.get(pk=3)
        self.assertEqual(p.attr.boolean, True)
        ser = ProductAttributeValueSerializer(
            data={"name": "Boolean", "code": "boolean", "value": False, "product": 3}
        )
        self.assertTrue(ser.is_valid(), str(ser.errors))
        obj = ser.save()
        self.assertEqual(obj.value, False)

        p = Product.objects.get(pk=p.pk)
        self.assertEqual(p.attr.boolean, False)

    def test_productattributevalueserializer_boolean_error(self):
        p = Product.objects.get(pk=3)
        self.assertEqual(p.attr.boolean, True)
        ser = ProductAttributeValueSerializer(
            data={"name": "Boolean", "code": "boolean", "value": object, "product": 3}
        )
        self.assertFalse(
            ser.is_valid(), "This should not validate, an object is not a boolean"
        )
        self.assertDictEqual(
            ser.errors,
            {
                "value": [
                    "Error assigning `<class 'object'>` to boolean, Must be a boolean."
                ]
            },
        )

        ser = ProductAttributeValueSerializer(
            data={"name": "Boolean", "code": "boolean", "value": None, "product": 3}
        )
        self.assertFalse(
            ser.is_valid(), "This should not validate, empty is not allowed"
        )
        self.assertDictEqual(ser.errors, {"value": ["Attribute boolean is required."]})

        ser = ProductAttributeValueSerializer(
            data={"name": "Boolean", "code": "boolean", "value": 0, "product": 3}
        )
        self.assertFalse(
            ser.is_valid(), "This should not validate, an object is not a boolean"
        )
        self.assertDictEqual(
            ser.errors,
            {"value": ["Error assigning `0` to boolean, Must be a boolean."]},
        )

        ser = ProductAttributeValueSerializer(
            data={"name": "Boolean", "code": "boolean", "value": "", "product": 3}
        )
        self.assertFalse(
            ser.is_valid(), "This should not validate, an object is not a boolean"
        )
        self.assertDictEqual(
            ser.errors, {"value": ["Error assigning `` to boolean, Must be a boolean."]}
        )

    def test_productattributevalueserializer_float(self):
        p = Product.objects.get(pk=3)
        self.assertEqual(p.attr.float, 3.2)
        ser = ProductAttributeValueSerializer(
            data={"name": "Float", "code": "float", "value": 7.78, "product": 3}
        )
        self.assertTrue(ser.is_valid(), str(ser.errors))
        obj = ser.save()
        self.assertEqual(obj.value, 7.78)

        p = Product.objects.get(pk=p.pk)
        self.assertEqual(p.attr.float, 7.78)

        ser = ProductAttributeValueSerializer(
            data={"name": "Float", "code": "float", "value": 7, "product": 3}
        )
        self.assertTrue(ser.is_valid(), "If the value is an int it should still work")
        obj = ser.save()
        self.assertEqual(obj.value, 7)

        p = Product.objects.get(pk=p.pk)
        self.assertEqual(p.attr.float, 7)

        ser = ProductAttributeValueSerializer(
            data={"name": "Float", "code": "float", "value": "7.78", "product": 3}
        )
        self.assertTrue(ser.is_valid(), "If a string is a float it should still work")
        obj = ser.save()
        self.assertEqual(obj.value, 7.78)

        p = Product.objects.get(pk=p.pk)
        self.assertEqual(p.attr.float, 7.78)

    def test_productattributevalueserializer_float_error(self):
        p = Product.objects.get(pk=3)
        self.assertEqual(p.attr.float, 3.2)
        ser = ProductAttributeValueSerializer(
            data={"name": "Float", "code": "float", "value": {}, "product": 3}
        )
        self.assertFalse(
            ser.is_valid(), "This should not be valid, a dict is not a float"
        )
        self.assertErrorStartsWith(
            ser,
            "value",
            "Error assigning `{}` to float",
        )

        ser = ProductAttributeValueSerializer(
            data={"name": "Float", "code": "float", "value": object, "product": 3}
        )
        self.assertFalse(
            ser.is_valid(), "This should not be valid, an object is not a float"
        )
        self.assertErrorStartsWith(
            ser,
            "value",
            "Error assigning `<class 'object'>` to float",
        )

        ser = ProductAttributeValueSerializer(
            data={"name": "Float", "code": "float", "value": "my value", "product": 3}
        )
        self.assertFalse(
            ser.is_valid(), "This should not be valid, a string is not a float"
        )
        self.assertDictEqual(
            ser.errors,
            {"value": ["Error assigning `my value` to float, Must be a float."]},
        )

    def test_productattributevalueserializer_html(self):
        p = Product.objects.get(pk=3)
        self.assertEqual(p.attr.html, "<p>I <strong>am</strong> a test</p>")
        ser = ProductAttributeValueSerializer(
            data={"name": "Html", "code": "html", "value": "<p>koe</p>", "product": 3}
        )
        self.assertTrue(ser.is_valid(), str(ser.errors))
        obj = ser.save()
        self.assertEqual(obj.value, "<p>koe</p>")

        p = Product.objects.get(pk=p.pk)
        self.assertEqual(p.attr.html, "<p>koe</p>")

    def test_productattributevalueserializer_html_error(self):
        p = Product.objects.get(pk=3)
        self.assertEqual(p.attr.text, "I am some kind of text")
        ser = ProductAttributeValueSerializer(
            data={"name": "Html", "code": "html", "value": 4, "product": 3}
        )
        self.assertFalse(ser.is_valid(), "This should fail")

        ser = ProductAttributeValueSerializer(
            data={"name": "Html", "code": "html", "value": None, "product": 3}
        )
        self.assertFalse(ser.is_valid(), "This should fail")
        self.assertDictEqual(ser.errors, {"value": ["Attribute html is required."]})

        ser = ProductAttributeValueSerializer(
            data={"name": "Html", "code": "html", "value": object, "product": 3}
        )
        self.assertFalse(ser.is_valid(), "This should fail")

    def test_productattributevalueserializer_date(self):
        p = Product.objects.get(pk=3)
        start_date = datetime.date(2018, 1, 2)
        self.assertEqual(p.attr.date, start_date)
        ser = ProductAttributeValueSerializer(
            data={"name": "Date", "code": "date", "value": "2030-03-03", "product": 3}
        )
        new_date = datetime.date(2030, 3, 3)
        self.assertTrue(ser.is_valid(), str(ser.errors))
        obj = ser.save()
        self.assertEqual(obj.value, new_date)

        p = Product.objects.get(pk=p.pk)
        self.assertEqual(p.attr.date, new_date)

        ser = ProductAttributeValueSerializer(
            data={
                "name": "Date",
                "code": "date",
                "value": datetime.date(2016, 4, 12),
                "product": 3,
            }
        )
        new_date = datetime.date(2016, 4, 12)
        self.assertTrue(ser.is_valid(), str(ser.errors))
        obj = ser.save()
        self.assertEqual(obj.value, new_date)

        p = Product.objects.get(pk=p.pk)
        self.assertEqual(p.attr.date, new_date)

    def test_productattributevalueserializer_date_error(self):
        ser = ProductAttributeValueSerializer(
            data={"name": "Date", "code": "date", "value": "2030", "product": 3}
        )
        self.assertFalse(ser.is_valid(), "This should not validate")
        self.assertErrorStartsWith(
            ser, "value", "Date has wrong format. Use one of these formats instead:"
        )

        ser = ProductAttributeValueSerializer(
            data={"name": "Date", "code": "date", "value": "zult", "product": 3}
        )
        self.assertFalse(ser.is_valid(), "This should not validate")
        self.assertErrorStartsWith(
            ser, "value", "Date has wrong format. Use one of these formats instead:"
        )

        ser = ProductAttributeValueSerializer(
            data={"name": "Date", "code": "date", "value": None, "product": 3}
        )
        self.assertFalse(ser.is_valid(), "This should not validate")
        self.assertDictEqual(ser.errors, {"value": ["Attribute date is required."]})

        ser = ProductAttributeValueSerializer(
            data={"name": "Date", "code": "date", "value": {}, "product": 3}
        )
        self.assertFalse(ser.is_valid(), "This should not validate")
        self.assertErrorStartsWith(
            ser, "value", "Date has wrong format. Use one of these formats instead:"
        )

    def test_productattributevalueserializer_datetime(self):
        start_date = make_aware(datetime.datetime(2018, 1, 2, 10, 45))
        p = Product.objects.get(pk=3)
        self.assertEqual(p.attr.datetime, start_date)
        ser = ProductAttributeValueSerializer(
            data={
                "name": "Datetime",
                "code": "datetime",
                "value": "2030-03-03T01:12",
                "product": 3,
            }
        )
        new_date = make_aware(datetime.datetime(2030, 3, 3, 1, 12))
        self.assertTrue(ser.is_valid(), str(ser.errors))
        obj = ser.save()
        self.assertEqual(obj.value, new_date)

        p = Product.objects.get(pk=p.pk)
        self.assertEqual(p.attr.datetime, new_date)

    def test_productattributevalueserializer_datetime_error(self):
        ser = ProductAttributeValueSerializer(
            data={
                "name": "Datetime",
                "code": "datetime",
                "value": "2030-03-03LOL01:12",
                "product": 3,
            }
        )
        self.assertFalse(ser.is_valid(), str(ser.errors))
        self.assertErrorStartsWith(
            ser, "value", "Datetime has wrong format. Use one of these formats instead:"
        )

        ser = ProductAttributeValueSerializer(
            data={"name": "Datetime", "code": "datetime", "value": None, "product": 3}
        )
        self.assertFalse(ser.is_valid(), str(ser.errors))
        self.assertDictEqual(ser.errors, {"value": ["Attribute datetime is required."]})

        ser = ProductAttributeValueSerializer(
            data={"name": "Datetime", "code": "datetime", "value": list, "product": 3}
        )
        self.assertFalse(ser.is_valid(), str(ser.errors))
        self.assertErrorStartsWith(
            ser, "value", "Datetime has wrong format. Use one of these formats instead:"
        )

    def test_productattributevalueserializer_multioption(self):
        p = Product.objects.get(pk=3)
        self.assertEqual([str(o) for o in p.attr.multioption], ["Small", "Large"])

        ser = ProductAttributeValueSerializer(
            data={
                "name": "Multioption",
                "code": "multioption",
                "value": ["Large"],
                "product": 3,
            }
        )
        self.assertTrue(ser.is_valid(), str(ser.errors))
        obj = ser.save()
        self.assertEqual([str(o) for o in obj.value], ["Large"])

        p = Product.objects.get(pk=p.pk)
        self.assertEqual([str(o) for o in p.attr.multioption], ["Large"])

    def test_productattributevalueserializer_multioption_error(self):
        ser = ProductAttributeValueSerializer(
            data={
                "name": "Multioption",
                "code": "multioption",
                "value": [],
                "product": 3,
            }
        )
        self.assertFalse(ser.is_valid(), "This should not validate")
        self.assertDictEqual(
            ser.errors, {"value": ["Attribute multioption is required."]}
        )

        ser = ProductAttributeValueSerializer(
            data={
                "name": "Multioption",
                "code": "multioption",
                "value": None,
                "product": 3,
            }
        )
        self.assertFalse(ser.is_valid(), "This should not validate")
        self.assertDictEqual(
            ser.errors, {"value": ["Attribute multioption is required."]}
        )

        ser = ProductAttributeValueSerializer(
            data={
                "name": "Multioption",
                "code": "multioption",
                "value": ["Large", "kip", "geit"],
                "product": 3,
            }
        )
        self.assertFalse(ser.is_valid(), "This should not validate")
        self.assertDictEqual(
            ser.errors, {"value": ["multioption: Option geit,kip does not exist."]}
        )

    @mock.patch("oscarapi.utils.download.urlopen")
    def test_productattributevalueserializer_image(self, urlopen):
        urlopen.return_value = open(
            join(dirname(__file__), "testdata", "image.jpg"),
            "rb",
        )

        p = Product.objects.get(pk=3)
        request = self.factory.get("%simages/nao-robot.jpg" % settings.STATIC_URL)

        ser = ProductAttributeValueSerializer(
            data={
                "name": "Image",
                "code": "image",
                "value": "https://example.com/testdata/image.jpg",
                "product": 3,
            },
            context={"request": request},
        )

        self.assertTrue(ser.is_valid(), str(ser.errors))
        ser.save()
        p.refresh_from_db()
        self.assertTrue(p.attribute_values.filter(attribute__code="image").exists())

    @mock.patch("oscarapi.utils.download.urlopen")
    def test_productattributevalueserializer_file(self, urlopen):
        urlopen.return_value = open(
            join(dirname(__file__), "testdata", "test.pdf"),
            "rb",
        )

        p = Product.objects.get(pk=3)
        request = self.factory.get("%simages/nao-robot.jpg" % settings.STATIC_URL)

        ser = ProductAttributeValueSerializer(
            data={
                "name": "File",
                "code": "file",
                "value": "https://example.com/testdata/test.pdf",
                "product": 3,
            },
            context={"request": request},
        )

        self.assertTrue(ser.is_valid(), str(ser.errors))
        ser.save()
        p.refresh_from_db()
        self.assertTrue(p.attribute_values.filter(attribute__code="file").exists())


class CategoryFieldTest(_ProductSerializerTest):
    def test_write(self):
        "New categories should be created by the field if needed."
        with self.settings(
            CACHES={
                "default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}
            }
        ):
            self.assertEqual(Category.objects.count(), 1)
            ser = CategoryField(many=True, required=False)
            data = ["Henk > is > een > keel", "En > klaas > is > er > ook > een"]
            validated_data = ser.run_validation(data)
            self.assertEqual(len(validated_data), 2)
            first, second = validated_data
            self.assertEqual(Category.objects.count(), 11)
            self.assertEqual(first.full_slug, "henk/is/een/keel")
            self.assertEqual(second.full_slug, "en/klaas/is/er/ook/een")

    def test_read(self):
        "The field should display categories as a hierarchical string with >"
        self.test_write()
        ser = CategoryField(many=True, required=False)
        val = ser.to_representation(Category.objects.filter(pk__in=[7, 4]))
        self.assertListEqual(val, ["Henk > is > een", "En > klaas"])

    def test_existing_cayegorries_are_not_duplicated(self):
        self.test_write()
        ser = CategoryField(many=True, required=False)
        data = ["Henk > is > een > keel", "En > klaas > is > er > ook > een"]
        validated_data = ser.run_validation(data)
        self.assertEqual(len(validated_data), 2)
        self.assertEqual(
            Category.objects.count(), 11, "No extra categories should have been created"
        )


@skipIf(settings.OSCARAPI_BLOCK_ADMIN_API_ACCESS, "Admin API is not enabled")
class CategoryCodesTest(APITest):
    fixtures = _ProductSerializerTest.fixtures

    def setUp(self):
        super().setUp()
        self.shoes = Category.add_root(name="Shoes", code="shoes")
        self.shirts = Category.add_root(name="Shirts", code="shirts")
        self.uncoded = Category.add_root(name="Uncoded")
        self.product = Product.objects.get(pk=1)
        self.product.categories.set([self.shoes])
        self.url = reverse("admin-product-detail", args=(self.product.pk,))
        self.login("admin", "admin")

    def send(self, method, status_code=200, **data):
        data.setdefault("product_class", self.product.product_class.slug)
        data.setdefault("slug", self.product.slug)
        data.setdefault("structure", self.product.structure)
        response = getattr(self.client, method)(
            self.url, json.dumps(data), content_type="application/json"
        )
        self.assertEqual(response.status_code, status_code, response.data)
        return response

    def assertCategories(self, *categories):
        self.assertCountEqual(self.product.categories.all(), categories)

    def test_get(self):
        self.product.categories.add(self.uncoded)
        data = self.client.get(self.url).data
        self.assertEqual(data["category_codes"], ["shoes"])
        self.assertCountEqual(data["categories"], ["Shoes", "Uncoded"])

    def test_public_api_has_no_category_codes(self):
        url = reverse("product-detail", args=(self.product.pk,))
        data = self.client.get(url).data
        self.assertIn("categories", data)
        self.assertNotIn("category_codes", data)

    def test_post(self):
        response = self.client.post(
            reverse("admin-product-list"),
            json.dumps(
                {
                    "product_class": self.product.product_class.slug,
                    "slug": "new-product",
                    "category_codes": ["shoes", "shirts"],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertCountEqual(response.data["category_codes"], ["shoes", "shirts"])
        self.product = Product.objects.get(slug="new-product")
        self.assertCategories(self.shoes, self.shirts)

    def test_put_replaces(self):
        response = self.send("put", category_codes=["shirts"])
        self.assertEqual(response.data["category_codes"], ["shirts"])
        self.assertCategories(self.shirts)

    def test_put_empty_codes_removes_all(self):
        self.send("put", category_codes=[])
        self.assertCategories()

    def test_put_without_codes_or_names_changes_nothing(self):
        self.send("put")
        self.assertCategories(self.shoes)

    def test_patch_adds(self):
        self.send("patch", category_codes=["shirts"])
        self.assertCategories(self.shoes, self.shirts)

    def test_repeated_code(self):
        self.send("put", category_codes=["shirts", "shirts"])
        self.assertCategories(self.shirts)

    def test_unknown_code(self):
        response = self.send(
            "put", 400, slug="changed", category_codes=["shirts", "nope"]
        )
        self.assertEqual(list(response.data), ["category_codes"])
        self.assertIn("nope", str(response.data["category_codes"]))
        self.assertCategories(self.shoes)
        self.assertFalse(Product.objects.filter(slug="changed").exists())

    def test_names_only(self):
        self.send("put", categories=["Shirts", "Brand > New"])
        self.assertCategories(self.shirts, Category.objects.get(name="New"))

    def test_codes_win_over_names(self):
        self.send("put", categories=["Brand > New"], category_codes=["shirts"])
        self.assertCategories(self.shirts)
        self.assertFalse(Category.objects.filter(name="Brand").exists())

    def test_names_are_used_when_codes_are_empty(self):
        self.send("put", categories=["Shirts"], category_codes=[])
        self.assertCategories(self.shirts)

    def test_sending_back_uncoded_categories_keeps_them(self):
        self.product.categories.set([self.uncoded])
        data = self.client.get(self.url).data
        self.send(
            "put",
            categories=data["categories"],
            category_codes=data["category_codes"],
        )
        self.assertCategories(self.uncoded)


@skipIf(settings.OSCARAPI_BLOCK_ADMIN_API_ACCESS, "Admin API is not enabled")
class AdminProductSerializerTest(_ProductSerializerTest):
    def test_create_product(self):
        "Products should be created by the serializer if needed"
        ser = AdminProductSerializer(
            data={"product_class": "testtype", "slug": "new-product"}
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()
        self.assertEqual(obj.pk, 6, "Should be new object, with a high pk")
        self.assertEqual(obj.product_class.slug, "testtype")
        self.assertEqual(obj.slug, "new-product")

    def test_create_child_product(self):
        "Child Products should not have product class and categories"
        ser = AdminProductSerializer(
            data={
                "product_class": "testtype",
                "slug": "new-product",
                "categories": ["Clothing"],
                "structure": "child",
                "parent": 1,
            }
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()
        self.assertEqual(obj.pk, 6, "Should be new object, with a high pk")
        self.assertEqual(obj.product_class, None)
        self.assertFalse(obj.categories.exists())
        self.assertEqual(obj.slug, "new-product")

    def test_modify_product(self):
        "We should a able to change product fields."
        product = Product.objects.get(pk=3)
        self.assertEqual(product.upc, "attrtypestest")
        self.assertEqual(product.description, "<p>It is a test for the attributes</p>")

        ser = AdminProductSerializer(
            data={
                "product_class": "testtype",
                "slug": "lots-of-attributes",
                "description": "Henk",
            },
            instance=product,
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()
        self.assertEqual(obj.pk, 3, "product should be the same as passed as instance")
        self.assertEqual(obj.upc, "attrtypestest")
        self.assertEqual(obj.description, "Henk")

    def test_modify_product_error(self):
        """When modifying an attribute, enough information should be passed to be
        able to identify the attribute. An error message should indicate
        missing information"""
        product = Product.objects.get(pk=3)
        self.assertEqual(product.upc, "attrtypestest")
        self.assertEqual(product.description, "<p>It is a test for the attributes</p>")

        ser = AdminProductSerializer(
            data={
                "product_class": "testtype",
                "slug": "lots-of-attributes",
                "description": "Henk",
                "attributes": [{"name": "Text", "value": "Blaat blaat"}],
            },
            instance=product,
        )
        self.assertFalse(ser.is_valid(), "Should fail because of missing code")
        self.assertEqual(list(ser.errors), ["attributes"])
        self.assertEqual(
            str(ser.errors["attributes"][0]["code"]), "This field is required."
        )

    def test_switch_product_class(self):
        """When the product class is switched, the product should only have
        attributes from the new product class."""
        product = Product.objects.get(pk=3)
        self.assertEqual(product.attribute_values.count(), 11)
        self.assertEqual(product.attr.boolean, True)
        self.assertEqual(product.attr.date, datetime.date(2018, 1, 2))
        self.assertEqual(
            product.attr.datetime, make_aware(datetime.datetime(2018, 1, 2, 10, 45))
        )
        self.assertEqual(product.attr.float, 3.2)
        self.assertEqual(product.attr.html, "<p>I <strong>am</strong> a test</p>")
        self.assertEqual(product.attr.integer, 7)
        self.assertEqual([str(a) for a in product.attr.multioption], ["Small", "Large"])
        self.assertEqual(str(product.attr.option), "Small")

        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "lots-of-attributes",
                "description": "Henk",
                "attributes": [{"name": "Size", "value": "Large", "code": "size"}],
            },
            instance=product,
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()
        self.assertEqual(obj.pk, 3, "product should be the same as passed as instance")
        self.assertEqual(obj.product_class.slug, "t-shirt")

        self.assertEqual(
            obj.attribute_values.count(),
            1,
            "Only one attribute should be present now, because the new "
            "product class has none of the old atributes",
        )
        self.assertEqual(str(obj.attr.size), "Large")

        with self.assertRaises(AttributeError):
            self.assertNotEqual(obj.attr.date, datetime.date(2018, 1, 2))
        with self.assertRaises(AttributeError):
            self.assertNotEqual(obj.attr.boolean, True)
        with self.assertRaises(AttributeError):
            self.assertNotEqual(
                obj.attr.datetime, make_aware(datetime.datetime(2018, 1, 2, 10, 45))
            )
        with self.assertRaises(AttributeError):
            self.assertNotEqual(obj.attr.float, 3.2)
        with self.assertRaises(AttributeError):
            self.assertNotEqual(obj.attr.html, "<p>I <strong>am</strong> a test</p>")
        with self.assertRaises(AttributeError):
            self.assertNotEqual(obj.attr.integer, 7)
        with self.assertRaises(AttributeError):
            self.assertNotEqual(
                [str(a) for a in obj.attr.multioption], ["Small", "Large"]
            )
        with self.assertRaises(AttributeError):
            self.assertNotEqual(str(obj.attr.option), "Small")

    def test_switch_product_class_patch(self):
        """
        When using patch switching product class should keep existing attributes
        as much as possible. That means we have to look for an existing attribute
        on the new product class with the same code and switch the attribute
        value to that attribute. The rest of the attributes MUST be deleted or
        they may cause errors.
        """
        product = Product.objects.get(pk=3)
        self.assertEqual(product.attribute_values.count(), 11)
        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "lots-of-attributes",
                "description": "Henk",
                "attributes": [{"name": "Size", "value": "Large", "code": "size"}],
            },
            instance=product,
            partial=True,
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()

        self.assertEqual(
            obj.attribute_values.count(),
            2,
            "One old attribute is also present on the new product class, so should not be deleted",
        )
        self.assertEqual(str(obj.attr.size), "Large")
        self.assertEqual(obj.attr.text, "I am some kind of text")
        with self.assertRaises(AttributeError):
            self.assertNotEqual(obj.attr.date, datetime.date(2018, 1, 2))
        with self.assertRaises(AttributeError):
            self.assertNotEqual(obj.attr.boolean, True)
        with self.assertRaises(AttributeError):
            self.assertNotEqual(
                obj.attr.datetime, make_aware(datetime.datetime(2018, 1, 2, 10, 45))
            )
        with self.assertRaises(AttributeError):
            self.assertNotEqual(obj.attr.float, 3.2)
        with self.assertRaises(AttributeError):
            self.assertNotEqual(obj.attr.html, "<p>I <strong>am</strong> a test</p>")
        with self.assertRaises(AttributeError):
            self.assertNotEqual(obj.attr.integer, 7)
        with self.assertRaises(AttributeError):
            self.assertNotEqual(
                [str(a) for a in obj.attr.multioption], ["Small", "Large"]
            )
        with self.assertRaises(AttributeError):
            self.assertNotEqual(str(obj.attr.option), "Small")

    def test_add_stockrecords(self):
        "Stockrecords should be added when new."
        product = Product.objects.get(pk=3)
        self.assertEqual(product.stockrecords.count(), 0)

        ser = AdminProductSerializer(
            data={
                "product_class": "testtype",
                "slug": "lots-of-attributes",
                "description": "Henk",
                "stockrecords": [
                    {
                        "partner_sku": "keiko",
                        "price": "53.67",
                        "partner": "http://testserver/api/admin/partners/1/",
                    }
                ],
            },
            instance=product,
        )

        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()
        self.assertEqual(obj.stockrecords.count(), 1)

    def test_modify_stockrecords(self):
        """Even without specifying product id the serializer should be able to
        detect that we are modifying an existing stockrecord because slug is
        unique for stockrecord"""
        product = Product.objects.get(pk=1)
        self.assertEqual(product.stockrecords.count(), 1)
        stockrecord = product.stockrecords.get()
        self.assertEqual(stockrecord.price, decimal.Decimal("10"))

        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "oscar-t-shirt",
                "description": "Henk",
                "stockrecords": [
                    {
                        "partner_sku": "clf-large",
                        "price": "53.67",
                        "partner": "http://testserver/api/admin/partners/1/",
                    }
                ],
            },
            instance=product,
        )

        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()
        self.assertEqual(obj.pk, 1, "product should be the same as passed as instance")
        self.assertEqual(obj.stockrecords.count(), 1)
        stockrecord.refresh_from_db()
        self.assertEqual(stockrecord.price, decimal.Decimal("53.67"))

    def test_add_stockrecords_error(self):
        "It should not be possible to have multiple stockrecords with same sku for the same partner"
        product = Product.objects.get(pk=1)
        self.assertEqual(product.stockrecords.count(), 1)
        stockrecord = product.stockrecords.get()
        self.assertEqual(stockrecord.price, decimal.Decimal("10"))

        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "oscar-t-shirt",
                "description": "Henk",
                "stockrecords": [
                    {
                        "partner_sku": "clf-med",
                        "price": "53.67",
                        "partner": "http://testserver/api/admin/partners/1/",
                    }
                ],
            },
            instance=product,
        )

        self.assertFalse(ser.is_valid(), "This test should fail the uniqueness test.")

    @mock.patch("oscarapi.utils.download.urlopen")
    def test_add_images(self, urlopen):
        "Adding images should work just fine"
        urlopen.return_value = open(
            join(dirname(__file__), "testdata", "image.jpg"),
            "rb",
        )

        product = Product.objects.get(pk=3)
        self.assertEqual(product.images.count(), 0)

        request = self.factory.get("%simages/nao-robot.jpg" % settings.STATIC_URL)
        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "oscar-t-shirt",
                "description": "Henk",
                "images": [
                    {
                        "original": "https://example.com/testdata/image.jpg",
                        "caption": "HA! IK HEET HARRIE",
                    }
                ],
            },
            instance=product,
            context={"request": request},
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()
        self.assertEqual(obj.pk, 3, "product should be the same as passed as instance")
        self.assertEqual(obj.images.count(), 1)
        image = obj.images.get()
        self.assertEqual(image.caption, "HA! IK HEET HARRIE")

    @override_settings(FILE_UPLOAD_MAX_MEMORY_SIZE=1)
    def test_add_image_over_max_size_limit(self):
        # pylint: disable=no-value-for-parameter
        self.test_add_images()

    @override_settings(MEDIA_ROOT=tempfile.gettempdir())
    def test_add_local_image(self):
        # Copy our fixture image to our temporary media folder
        shutil.copy2(
            join(dirname(__file__), "testdata", "image.jpg"), settings.MEDIA_ROOT
        )

        product = Product.objects.get(pk=3)
        self.assertEqual(product.images.count(), 0)

        request = self.factory.get("%simages/nao-robot.jpg" % settings.STATIC_URL)
        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "oscar-t-shirt",
                "description": "Henk",
                "images": [
                    {
                        "original": (
                            "https://testserver/%s/image.jpg" % settings.MEDIA_ROOT
                        ),
                        "caption": "HA! IK HEET HARRIE",
                    }
                ],
            },
            instance=product,
            context={"request": request},
        )
        self.assertTrue(ser.is_valid())
        obj = ser.save()
        self.assertEqual(obj.pk, 3, "product should be the same as passed as instance")
        self.assertEqual(obj.images.count(), 1)
        image = obj.images.get()
        self.assertEqual(image.caption, "HA! IK HEET HARRIE")

    @mock.patch("oscarapi.utils.download.urlopen")
    def test_add_broken_image(self, urlopen):
        urlopen.side_effect = HTTPError(
            url="https://example.com/testdata/image.jpg",
            code=404,
            msg="Not Found",
            hdrs={},
            fp=None,
        )

        product = Product.objects.get(pk=3)
        self.assertEqual(product.images.count(), 0)

        request = self.factory.get("%simages/nao-robot.jpg" % settings.STATIC_URL)
        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "oscar-t-shirt",
                "description": "Henk",
                "images": [
                    {
                        "original": (
                            "https://example.com/image-that-does-not-exist-at-all.png"
                        ),
                        "caption": "HA! IK HEET HARRIE",
                    }
                ],
            },
            instance=product,
            context={"request": request},
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        with self.assertRaises(exceptions.ValidationError):
            ser.save()

        product.refresh_from_db()
        self.assertEqual(product.images.count(), 0)

    @mock.patch("oscarapi.utils.download.urlopen")
    def test_modify_images(self, urlopen):
        "The serializer should automatically detect that an image already exists and update it"
        urlopen.return_value = open(
            join(dirname(__file__), "testdata", "image.jpg"),
            "rb",
        )

        product = Product.objects.get(pk=1)
        self.assertEqual(product.images.count(), 1)

        image = product.images.get()
        self.assertEqual(image.original.name, "images/products/2019/05/image.jpg")
        self.assertEqual(image.caption, "I'm a cow")

        request = self.factory.get("%simages/nao-robot.jpg" % settings.STATIC_URL)
        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "oscar-t-shirt",
                "description": "Henk",
                "images": [
                    {
                        "original": "https://example.com/testdata/image.jpg",
                        "caption": "HA! IK HEET HARRIE",
                    }
                ],
            },
            instance=product,
            context={"request": request},
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()
        self.assertEqual(obj.pk, 1, "product should be the same as passed as instance")
        self.assertEqual(obj.images.count(), 1)
        image = obj.images.get()
        self.assertEqual(image.caption, "HA! IK HEET HARRIE")
        self.assertEqual(image.original.name, "images/products/2019/05/image.jpg")

    @mock.patch("oscarapi.utils.download.urlopen")
    def test_modify_images_with_hash(self, urlopen):
        "When a hash is included in the url, the serializer should not try to download an image that is allready present locally."
        urlopen.return_value.side_effect = Exception(
            "Should not be called because hash was set"
        )

        product = Product.objects.get(pk=1)
        self.assertEqual(product.images.count(), 1)

        image = product.images.get()
        self.assertEqual(image.original.name, "images/products/2019/05/image.jpg")
        self.assertEqual(image.caption, "I'm a cow")

        request = self.factory.get("%simages/nao-robot.jpg" % settings.STATIC_URL)
        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "oscar-t-shirt",
                "description": "Henk",
                "images": [
                    {
                        "original": "https://example.com/testdata/image.jpg?sha1=751499a82438277cb3cfb5db268bd41696739b3b",
                        "caption": "HA! IK HEET HoRRIE",
                    }
                ],
            },
            instance=product,
            context={"request": request},
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()
        self.assertEqual(obj.pk, 1, "product should be the same as passed as instance")
        self.assertEqual(obj.images.count(), 1)
        image = obj.images.get()
        self.assertEqual(image.caption, "HA! IK HEET HoRRIE")
        self.assertEqual(image.original.name, "images/products/2019/05/image.jpg")

    def test_add_options(self):
        self.assertEqual(Option.objects.count(), 0)
        product = Product.objects.get(pk=1)
        self.assertEqual(len(product.options), 0)

        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "oscar-t-shirt",
                "description": "Henk",
                "options": [{"name": "Opdruk", "code": "opdruk", "type": "text"}],
            },
            instance=product,
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()
        self.assertEqual(obj.pk, 1, "product should be the same as passed as instance")
        self.assertEqual(Option.objects.count(), 1)
        self.assertGreater(len(product.options), 0)

    def test_modify_options(self):
        self.test_add_options()
        product = Product.objects.get(pk=1)
        (opt,) = product.options
        self.assertEqual(opt.name, "Opdruk")
        self.assertEqual(len(product.options), 1)
        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "oscar-t-shirt",
                "description": "Henk",
                "options": [{"name": "Wous", "code": "opdruk", "type": "text"}],
            },
            instance=product,
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()
        self.assertEqual(obj.pk, 1, "product should be the same as passed as instance")
        (opt,) = obj.options
        self.assertEqual(opt.name, "Wous")
        self.assertEqual(Option.objects.count(), 1)

    def test_add_existing_options(self):
        self.test_add_options()
        self.assertEqual(Option.objects.count(), 1)
        product = Product.objects.get(pk=3)
        self.assertEqual(len(product.options), 0)

        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "oscar-t-shirt",
                "description": "Henk",
                "options": [{"name": "Opdruk", "code": "opdruk", "type": "text"}],
            },
            instance=product,
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()
        self.assertEqual(obj.pk, 3, "product should be the same as passed as instance")
        self.assertEqual(Option.objects.count(), 1)
        self.assertGreater(len(product.options), 0)

    def test_add_recommended_products(self):
        product = Product.objects.get(pk=1)
        self.assertEqual(product.recommended_products.count(), 0)

        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "oscar-t-shirt",
                "description": "Henk",
                "recommended_products": [reverse("product-detail", args=(3,))],
            },
            instance=product,
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()
        self.assertEqual(obj.recommended_products.count(), 1)

    def test_remove_recommended_products(self):
        self.test_add_recommended_products()
        product = Product.objects.get(pk=1)
        self.assertEqual(product.recommended_products.count(), 1)

        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "oscar-t-shirt",
                "description": "Henk",
                "recommended_products": [],
            },
            instance=product,
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()
        self.assertEqual(obj.recommended_products.count(), 0)

    def test_add_categories(self):
        product = Product.objects.get(pk=1)
        self.assertEqual(Category.objects.count(), 1)
        self.assertEqual(product.categories.count(), 1)
        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "oscar-t-shirt",
                "description": "Henk",
                "categories": [
                    "lal > hoe > laat > is > het",
                    "gin > flauw > idee > gast",
                ],
            },
            instance=product,
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()
        self.assertEqual(Category.objects.count(), 10)
        self.assertEqual(obj.categories.count(), 2)

    def test_remove_categories(self):
        self.test_add_categories()
        product = Product.objects.get(pk=1)
        self.assertEqual(Category.objects.count(), 10)
        self.assertEqual(product.categories.count(), 2)

        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "oscar-t-shirt",
                "description": "Henk",
                "categories": [],
            },
            instance=product,
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()
        self.assertEqual(Category.objects.count(), 10)
        self.assertEqual(obj.categories.count(), 0)

    def test_update_categories(self):
        "Partial update should only add categories never delete"
        product = Product.objects.get(pk=1)
        self.assertEqual(Category.objects.count(), 1)
        self.assertEqual(product.categories.count(), 1)
        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "oscar-t-shirt",
                "description": "Henk",
                "categories": ["there can be only one", "ok but two is the maximum"],
            },
            instance=product,
            partial=True,
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()
        self.assertEqual(obj.categories.count(), 3)

    def test_update_child_with_attributes(self):
        self.assertEqual(
            ProductAttributeValue.objects.filter(product_id=1).count(),
            1,
            "The parent has 1 attributes",
        )
        child_product = Product.objects.get(pk=2)

        # establish baseline
        self.assertEqual(
            ProductAttributeValue.objects.filter(product=child_product).count(),
            0,
            "The child has no attributes",
        )
        self.assertEqual(child_product.parent_id, 5)
        self.assertIsNone(child_product.product_class)
        self.assertEqual(child_product.upc, "child-1234")
        self.assertEqual(child_product.slug, "oscar-t-shirt-child")
        self.assertNotEqual(child_product.title, "Barrie is eigenlijk ook henk")

        # change only the product title
        ser = AdminProductSerializer(
            data={
                "parent": 1,
                "product_class": None,
                "upc": "child-1234",
                "slug": "oscar-t-shirt-child",
                "title": "Barrie is eigenlijk ook henk",
                "attributes": [],
            },
            instance=child_product,
            partial=True,
        )
        self.assertTrue(ser.is_valid(), str(ser.errors))
        ser.save()
        child_product.refresh_from_db()
        self.assertEqual(child_product.title, "Barrie is eigenlijk ook henk")
        self.assertEqual(
            ProductAttributeValue.objects.filter(product=child_product).count(),
            0,
            "The child has no attributes",
        )

    def test_update_child_attributes(self):
        self.assertEqual(
            ProductAttributeValue.objects.filter(product_id=1).count(),
            1,
            "The parent has 1 attributes",
        )
        child_product = Product.objects.get(pk=2)

        # establish baseline
        self.assertEqual(
            ProductAttributeValue.objects.filter(product=child_product).count(),
            0,
            "The child has no attributes",
        )
        self.assertIsNone(child_product.product_class)
        self.assertEqual(child_product.upc, "child-1234")
        self.assertEqual(child_product.slug, "oscar-t-shirt-child")
        self.assertNotEqual(child_product.title, "Barrie is eigenlijk ook henk")

        # change the product title and add an attribute
        ser = AdminProductSerializer(
            data={
                "parent": 1,
                "product_class": None,
                "upc": "child-1234",
                "slug": "oscar-t-shirt-child",
                "title": "Barrie is eigenlijk ook henk",
                "attributes": [{"code": "text", "value": "reten"}],
            },
            instance=child_product,
            partial=True,
        )
        self.assertTrue(ser.is_valid(), str(ser.errors))
        ser.save()
        child_product.refresh_from_db()
        self.assertEqual(child_product.title, "Barrie is eigenlijk ook henk")
        self.assertEqual(
            ProductAttributeValue.objects.filter(product=child_product).count(),
            1,
            "The child has now  1 attributes",
        )

    def test_update_attributes_to_parent_and_child(self):
        parent_product = Product.objects.get(pk=1)
        self.assertEqual(
            ProductAttributeValue.objects.filter(product=parent_product).count(),
            1,
            "The parent has 1 attributes",
        )
        ser = AdminProductSerializer(
            data={
                "parent": None,
                "product_class": "t-shirt",
                "upc": "1234",
                "slug": "oscar-t-shirt",
                "title": "Oscar is not a t-shirt",
                "attributes": [{"code": "text", "value": "Lots of text on the parent"}],
            },
            instance=parent_product,
            partial=True,
        )
        self.assertTrue(ser.is_valid(), str(ser.errors))
        ser.save()
        parent_product.refresh_from_db()
        self.assertEqual(
            ProductAttributeValue.objects.filter(product=parent_product).count(),
            2,
            "The parent now has 2 attributes",
        )

        child_product = Product.objects.get(pk=2)

        # establish baseline
        self.assertEqual(
            ProductAttributeValue.objects.filter(product=child_product).count(),
            0,
            "The child has no attributes",
        )
        self.assertIsNone(child_product.product_class)
        self.assertEqual(child_product.upc, "child-1234")
        self.assertEqual(child_product.slug, "oscar-t-shirt-child")
        self.assertNotEqual(child_product.title, "Barrie is eigenlijk ook henk")

        # change only the product title
        ser = AdminProductSerializer(
            data={
                "parent": 1,
                "product_class": None,
                "upc": "child-1234",
                "slug": "oscar-t-shirt-child",
                "title": "Barrie is eigenlijk ook henk",
                "attributes": [{"code": "size", "value": "Large"}],
            },
            instance=child_product,
            partial=True,
        )
        self.assertTrue(ser.is_valid(), str(ser.errors))
        ser.save()
        child_product.refresh_from_db()
        self.assertEqual(child_product.title, "Barrie is eigenlijk ook henk")
        self.assertEqual(
            ProductAttributeValue.objects.filter(product=child_product).count(),
            1,
            "The child has now  1 attributes",
        )


@skipIf(settings.OSCARAPI_BLOCK_ADMIN_API_ACCESS, "Admin API is not enabled")
class AdminProductSerializerStructureUpdateTest(_ProductSerializerTest):
    def test_parent_with_children_to_child(self):
        product = Product.objects.get(pk=5)
        new_parent = ProductFactory(structure="parent", categories=[])
        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "new-shirt",
                "structure": "child",
                "parent": new_parent.pk,
            },
            instance=product,
        )
        self.assertFalse(ser.is_valid(), "Should fail because parent has children")
        self.assertEqual(len(ser.errors), 1)
        self.assertIn("structure", ser.errors)

    def test_parent_without_children_to_child(self):
        product = Product.objects.get(pk=5)
        product.children.all().delete()
        new_parent = ProductFactory(structure="parent")
        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "new-shirt",
                "structure": "child",
                "categories": ["Clothing"],
                "stockrecords": [
                    {
                        "partner_sku": "henk-het-kind",
                        "price_currency": "EUR",
                        "price": "110.00",
                        "partner": "http://127.0.0.1:8000/api/admin/partners/1/",
                    }
                ],
                "parent": new_parent.pk,
            },
            instance=product,
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        new_product = ser.save()
        self.assertEqual(new_product.structure, "child")
        self.assertEqual(new_product.slug, "new-shirt")
        self.assertEqual(
            new_product.product_class, None, "Child products have no product class"
        )
        self.assertEqual(new_product.parent.pk, new_parent.pk)
        self.assertFalse(
            new_product.categories.exists(), "Child products cannot have categories"
        )
        self.assertTrue(new_product.stockrecords.exists())

    def test_standalone_to_child(self):
        product = Product.objects.get(pk=1)
        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "1234",
                "structure": "child",
                "parent": 5,
            },
            instance=product,
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        new_product = ser.save()
        self.assertEqual(new_product.structure, "child")
        self.assertEqual(new_product.slug, "1234")
        self.assertEqual(
            new_product.product_class, None, "Child products have no product class"
        )
        self.assertEqual(new_product.parent.pk, 5)
        self.assertFalse(
            new_product.categories.exists(), "Child products cannot have categories"
        )
        self.assertTrue(new_product.stockrecords.exists())

    def test_parent_with_children_to_standalone(self):
        product = Product.objects.get(pk=5)
        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "standalone-1234",
                "structure": "standalone",
            },
            instance=product,
        )
        self.assertFalse(ser.is_valid(), "Should fail because parent has children")
        self.assertEqual(len(ser.errors), 1)
        self.assertIn("structure", ser.errors)

    def test_parent_without_children_to_standalone(self):
        product = Product.objects.get(pk=5)
        product.children.all().delete()
        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "standalone-1234",
                "structure": "standalone",
                "categories": ["Clothing"],
                "stockrecords": [
                    {
                        "partner_sku": "henk-het-kind",
                        "price_currency": "EUR",
                        "price": "110.00",
                        "partner": "http://127.0.0.1:8000/api/admin/partners/1/",
                    }
                ],
            },
            instance=product,
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        new_product = ser.save()
        self.assertEqual(new_product.structure, "standalone")
        self.assertEqual(new_product.slug, "standalone-1234")
        self.assertEqual(new_product.product_class.pk, 1)
        self.assertEqual(new_product.parent, None)
        self.assertTrue(new_product.categories.exists())
        self.assertTrue(new_product.stockrecords.exists())

    def test_child_to_standalone(self):
        product = Product.objects.get(pk=2)
        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "standalone-1234",
                "structure": "standalone",
                "categories": ["Clothing"],
            },
            instance=product,
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        new_product = ser.save()
        self.assertEqual(new_product.structure, "standalone")
        self.assertEqual(new_product.slug, "standalone-1234")
        self.assertEqual(new_product.product_class.pk, 1)
        self.assertEqual(new_product.parent, None)
        self.assertTrue(new_product.categories.exists())
        self.assertTrue(new_product.stockrecords.exists())

    def test_child_to_parent(self):
        product = Product.objects.get(pk=2)
        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "new-parent-1234",
                "structure": "parent",
                "categories": ["Clothing"],
            },
            instance=product,
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        new_product = ser.save()
        self.assertEqual(new_product.structure, "parent")
        self.assertEqual(new_product.slug, "new-parent-1234")
        self.assertEqual(new_product.product_class.pk, 1)
        self.assertEqual(new_product.parent, None, "Parent products have no parent")
        self.assertTrue(new_product.categories.exists())
        self.assertFalse(
            new_product.stockrecords.exists(),
            "Parent products cannot have stockrecords",
        )

    def test_standalone_to_parent(self):
        product = Product.objects.get(pk=1)
        ser = AdminProductSerializer(
            data={
                "product_class": "t-shirt",
                "slug": "new-parent-1234",
                "structure": "parent",
                "categories": ["Clothing"],
            },
            instance=product,
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        new_product = ser.save()
        self.assertEqual(new_product.structure, "parent")
        self.assertEqual(new_product.slug, "new-parent-1234")
        self.assertEqual(new_product.product_class.pk, 1)
        self.assertEqual(new_product.parent, None)
        self.assertTrue(new_product.categories.exists())
        self.assertFalse(
            new_product.stockrecords.exists(),
            "Parent products cannot have stockrecords",
        )


@skipIf(settings.OSCARAPI_BLOCK_ADMIN_API_ACCESS, "Admin API is not enabled")
class TestProductAdmin(APITest):
    fixtures = [
        "product",
        "productcategory",
        "productattribute",
        "productclass",
        "productattributevalue",
        "category",
        "attributeoptiongroup",
        "attributeoption",
        "stockrecord",
        "partner",
        "productimage",
    ]

    def setUp(self):
        super(TestProductAdmin, self).setUp()
        with open(
            join(dirname(__file__), "testdata", "oscar-t-shirt.json"), encoding="utf-8"
        ) as p:
            self.tshirt = json.load(p)
        with open(
            join(dirname(__file__), "testdata", "lots-of-attributes.json"),
            encoding="utf-8",
        ) as p:
            self.attributes = json.load(p)
        with open(
            join(dirname(__file__), "testdata", "child-product.json"), encoding="utf-8"
        ) as p:
            self.child = json.load(p)
        with open(
            join(dirname(__file__), "testdata", "entity-product.json"), encoding="utf-8"
        ) as p:
            self.entity = json.load(p)

    def test_staff_has_no_access_by_default(self):
        "Staff users without explicit admin permissions should not be able to edit products"
        self.login("somebody", "somebody")
        data = deepcopy(self.attributes)
        data["slug"] = "keikeikke"
        data["upc"] = "roekoekoe"
        self.response = self.post("admin-product-list", **data)
        self.response.assertStatusEqual(403)

    def test_post_product(self):
        self.assertEqual(Product.objects.count(), 5)
        self.login("admin", "admin")
        data = deepcopy(self.attributes)
        data["slug"] = "keikeikke"
        data["upc"] = "roekoekoe"
        self.response = self.post("admin-product-list", **data)
        self.response.assertStatusEqual(201)
        self.assertEqual(Product.objects.count(), 6)

        data = deepcopy(self.tshirt)
        data["slug"] = "hoelahoepie"
        data["upc"] = "maalmaal"
        data["stockrecords"][0]["partner_sku"] = "kjdfshkshjfkh"
        self.response = self.post("admin-product-list", **data)
        self.response.assertStatusEqual(201)
        self.assertEqual(Product.objects.count(), 7)

    def test_put_product(self):
        self.login("admin", "admin")
        url = reverse("admin-product-detail", args=(3,))
        self.response = self.put(url, **self.attributes)
        self.response.assertStatusEqual(200)

        url = reverse("admin-product-detail", args=(1,))
        self.response = self.put(url, **self.tshirt)
        self.response.assertStatusEqual(200)

    def test_patch_product(self):
        self.login("admin", "admin")
        url = reverse("admin-product-detail", args=(3,))
        self.response = self.patch(url, **self.attributes)
        self.response.assertStatusEqual(200)

        url = reverse("admin-product-detail", args=(1,))
        self.response = self.patch(url, **self.tshirt)
        self.response.assertStatusEqual(200)

    def test_post_child_product(self):
        self.login("admin", "admin")
        data = deepcopy(self.child)
        data["slug"] = "child-hoepie"
        data["upc"] = "child-ding"
        data["stockrecords"] = [
            {
                "partner_sku": "henk-het-kind",
                "price_currency": "EUR",
                "price": "110.00",
                "partner": "http://127.0.0.1:8000/api/admin/partners/1/",
            }
        ]
        self.response = self.post("admin-product-list", **data)
        self.response.assertStatusEqual(201)

    def test_patch_product_custom(self):
        self.login("admin", "admin")
        self.response = self.put(
            "admin-product-list",
            **{"upc": 1234, "product_class": "t-shirt", "slug": "oscar-t-shirt-henk"},
        )
        self.response.assertStatusEqual(200)

    def test_put_product_ambiguous(self):
        self.login("admin", "admin")
        self.response = self.put(
            "admin-product-list",
            **{"product_class": "t-shirt", "slug": "oscar-t-shirt-henk"},
        )
        self.response.assertStatusEqual(404)

    def test_post_product_with_null_attributes(self):
        "Test creating a product with null attributes should return a 400 Bad Request"
        self.login("admin", "admin")
        data = {"product_class": "testtype", "slug": "test", "attributes": None}
        self.response = self.post("admin-product-list", **data)
        self.response.assertStatusEqual(400)

    def test_put_child(self):
        self.login("admin", "admin")
        url = reverse("admin-product-detail", args=(2,))
        self.response = self.put(url, **self.child)
        self.response.assertStatusEqual(200)

    def test_patch_child(self):
        self.login("admin", "admin")
        url = reverse("admin-product-detail", args=(2,))
        self.response = self.patch(url, **self.child)
        self.response.assertStatusEqual(200)

    def test_child_error(self):
        self.login("admin", "admin")
        url = reverse("admin-product-detail", args=(2,))
        data = deepcopy(self.child)
        data["parent"] = None
        self.response = self.patch(url, **data)
        self.response.assertStatusEqual(400)
        error = str(self.response["attributes"][0]["value"][0])
        self.assertEqual(
            error,
            "Can not find attribute if product_class is empty and parent is empty as well, child without parent?",
        )

    def test_entity_error(self):
        self.login("admin", "admin")
        url = reverse("admin-product-detail", args=(4,))

        with self.assertRaises(NotImplementedError) as e:
            self.response = self.put(url, **self.entity)

        msg = (
            "Writable Entity support requires a manual implementation, because "
            "it is not possible to guess how the value sent should be "
            "interpreted. You can override "
            "'oscarapi.serializers.hooks.entity_internal_value' to provide an "
            "implementation"
        )
        self.assertEqual(str(e.exception), msg)

    @mock.patch("oscarapi.utils.download.urlopen")
    def test_image_error(self, urlopen):
        urlopen.side_effect = HTTPError(
            url="https://example.com/testdata/image.jpg",
            code=404,
            msg="Not Found",
            hdrs={},
            fp=None,
        )

        self.login("admin", "admin")
        url = reverse("admin-product-detail", args=(2,))
        data = deepcopy(self.child)
        data["images"] = [{"original": "https://example.com/testdata/image.jpg"}]
        self.response = self.put(url, **data)
        self.response.assertStatusEqual(400)
        self.assertEqual(
            self.response.data,
            [
                "Error when downloading image https://example.com/testdata/image.jpg, 404: Not Found"
            ],
        )


class TestAttributeOptionGroupSerializer(APITest):
    fixtures = [
        "product",
        "productcategory",
        "productattribute",
        "productclass",
        "productattributevalue",
        "category",
        "attributeoptiongroup",
        "attributeoption",
        "stockrecord",
        "partner",
        "productimage",
    ]

    @skipIf(settings.OSCARAPI_BLOCK_ADMIN_API_ACCESS, "Admin API is not enabled")
    def test_put(self):
        self.login("admin", "admin")
        url = reverse("admin-attributeoptiongroup-detail", args=(1,))
        self.response = self.get(url)
        self.assertCountEqual(self.response["options"], ["Large", "Small"])
        self.response = self.put(
            url, options=["Large", "Medium", "Small", "Rokeol"], name="Sizes"
        )
        self.response.assertStatusEqual(200)
        self.assertCountEqual(
            self.response["options"], ["Large", "Medium", "Small", "Rokeol"]
        )

    @skipIf(settings.OSCARAPI_BLOCK_ADMIN_API_ACCESS, "Admin API is not enabled")
    def test_remove(self):
        self.test_put()
        url = reverse("admin-attributeoptiongroup-detail", args=(1,))
        self.response = self.put(url, options=["Small", "Rokeol"], name="Sizes")
        self.response.assertStatusEqual(200)
        self.assertCountEqual(self.response["options"], ["Small", "Rokeol"])

    def test_create(self):
        option_group = AttributeOptionGroup.objects.get()
        self.assertEqual(option_group.options.count(), 2)
        ser = AttributeOptionGroupSerializer(
            data={"options": ["zult", "blup", "knek"], "name": "Hanbrek"}
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()
        self.assertEqual(obj.options.count(), 3)

    def test_add_options(self):
        option_group = AttributeOptionGroup.objects.get()
        self.assertEqual(option_group.options.count(), 2)
        ser = AttributeOptionGroupSerializer(
            data={"options": ["Large", "Medium", "Small", "Rokeol"], "name": "Sizes"},
            instance=option_group,
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()
        self.assertEqual(obj.options.count(), 4)

    def test_remove_options(self):
        self.test_add_options()
        option_group = AttributeOptionGroup.objects.get()
        self.assertEqual(option_group.options.count(), 4)
        ser = AttributeOptionGroupSerializer(
            data={"options": ["Small"], "name": "Sizes"}, instance=option_group
        )
        self.assertTrue(ser.is_valid(), "Something wrong %s" % ser.errors)
        obj = ser.save()
        self.assertEqual(obj.options.count(), 1)

    def test_prevent_duplicate_group_creation(self):
        ser = AttributeOptionGroupSerializer(
            data={"options": ["Large", "Small"], "name": "Variants"}
        )
        self.assertTrue(ser.is_valid())
        obj1 = ser.save()
        ser2 = AttributeOptionGroupSerializer(
            data={"options": ["Small", "Large"], "name": "Variants"}
        )
        self.assertTrue(ser2.is_valid(), f"Unexpected validation error: {ser2.errors}")
        obj2 = ser2.save()
        self.assertEqual(
            obj1.id, obj2.id, "Duplicate group was created instead of reused"
        )
        self.assertEqual(
            AttributeOptionGroup.objects.filter(name="Variants").count(),
            1,
            "There should be only one group with the same name and options",
        )


class TestProductClassSerializer(APITest):
    fixtures = [
        "product",
        "productcategory",
        "productattribute",
        "productclass",
        "productattributevalue",
        "category",
        "attributeoptiongroup",
        "attributeoption",
        "stockrecord",
        "partner",
        "productimage",
    ]

    def setUp(self):
        super(TestProductClassSerializer, self).setUp()
        with open(
            join(dirname(__file__), "testdata", "product-class.json"), encoding="utf-8"
        ) as p:
            self.data = json.load(p)

    def test_find_existing_attribute_option_groups(self):
        o = AttributeOptionGroup.objects.get(name="Sizes")
        self.assertEqual(o.name, "Sizes")
        self.assertCountEqual(
            o.options.values_list("option", flat=True), ["Large", "Small"]
        )

        option = find_existing_attribute_option_group("Sizes", [{"option": "Large"}])
        self.assertIsNone(option)

        option = find_existing_attribute_option_group(
            "Sizes", [{"option": "Large"}, {"option": "Small"}]
        )
        self.assertEqual(option.name, "Sizes")
        self.assertCountEqual(
            option.options.values_list("option", flat=True), ["Large", "Small"]
        )

    def test_invalid_option_inputs_raise_errors(self):
        with self.assertRaises(ValueError) as ctx:
            find_existing_attribute_option_group("Sizes", [{"name": "Large"}])
        self.assertIn("Missing 'option' key", str(ctx.exception))

        with self.assertRaises(TypeError) as ctx:
            find_existing_attribute_option_group("Sizes", ["Large"])
        self.assertIn("Invalid option type", str(ctx.exception))

    @skipIf(settings.OSCARAPI_BLOCK_ADMIN_API_ACCESS, "Admin API is not enabled")
    def test_post_product_class(self):
        self.login("admin", "admin")
        self.assertEqual(ProductClass.objects.count(), 3)
        data = {"name": "henk", "slug": "henk"}
        self.response = self.post("admin-productclass-list", **data)
        self.response.assertStatusEqual(201)
        self.assertEqual(ProductClass.objects.count(), 4)

    @skipIf(settings.OSCARAPI_BLOCK_ADMIN_API_ACCESS, "Admin API is not enabled")
    def test_put_add_options(self):
        "We should be able to options with put"
        self.login("admin", "admin")
        pc = ProductClass.objects.get(slug="testtype")
        self.assertEqual(pc.options.count(), 0)

        url = reverse("admin-productclass-detail", args=("testtype",))
        self.response = self.get(url)
        self.response.assertStatusEqual(200)

        self.assertEqual(
            len(self.response["attributes"]), 11, "Initially there should be 11 options"
        )
        self.assertEqual(
            len(self.response["options"]), 0, "Initially there should be no options"
        )

        data = deepcopy(self.data)  # remove some of the attributes
        data["attributes"] = data["attributes"][:1]
        data["attributes"][0]["code"] = "my_new_code"
        self.response = self.put(url, **data)
        self.response.assertStatusEqual(200)
        self.assertEqual(len(self.response["attributes"]), 1)
        self.assertEqual(pc.options.count(), 1)
        self.assertEqual(len(self.response["options"]), 1)

    @skipIf(settings.OSCARAPI_BLOCK_ADMIN_API_ACCESS, "Admin API is not enabled")
    def test_put_add_attributes(self):
        "We should be able to add attributes with put"
        self.test_put_add_options()
        pc = ProductClass.objects.get(slug="testtype")
        self.assertEqual(pc.options.count(), 1)
        self.assertEqual(pc.attributes.count(), 1)

        url = reverse("admin-productclass-detail", args=("testtype",))
        data = deepcopy(self.data)
        data["options"] = []
        self.response = self.put(url, **data)
        self.response.assertStatusEqual(200)
        self.assertEqual(len(self.response["attributes"]), 11)
        self.assertEqual(len(self.response["options"]), 0)
        self.assertIsNotNone(
            find_existing_attribute_option_group(
                "Sizes", [{"option": "Large"}, {"option": "Small"}]
            )
        )

    @skipIf(settings.OSCARAPI_BLOCK_ADMIN_API_ACCESS, "Admin API is not enabled")
    def test_option_group(self):
        "Updating an options group should create new options groups when needed"
        self.assertEqual(AttributeOptionGroup.objects.count(), 1)
        self.assertIsNotNone(
            find_existing_attribute_option_group(
                "Sizes", [{"option": "Large"}, {"option": "Small"}]
            )
        )

        self.test_put_add_attributes()

        self.assertEqual(AttributeOptionGroup.objects.count(), 3)
        self.assertIsNotNone(
            find_existing_attribute_option_group(
                "Sizes", [{"option": "Large"}, {"option": "Small"}]
            )
        )
        self.assertIsNotNone(
            find_existing_attribute_option_group(
                "Sizes",
                [{"option": "Large"}, {"option": "Small"}, {"option": "Extreme"}],
            )
        )
        self.assertIsNotNone(
            find_existing_attribute_option_group(
                "Sizes",
                [{"option": "Large"}, {"option": "Small"}, {"option": "Humongous"}],
            )
        )

        data = deepcopy(self.data)
        data["attributes"] = [
            {
                "option_group": {
                    "options": ["Large", "Small", "Humongous", "Megalomaniac"],
                    "name": "Sizes",
                },
                "name": "multioption",
                "code": "my_new_multioption",
                "type": "multi_option",
                "required": True,
                "product_class": "testtype",
            }
        ]
        url = reverse("admin-productclass-detail", args=("testtype",))
        self.response = self.put(url, **data)
        self.response.assertStatusEqual(200)
        self.assertEqual(len(self.response["attributes"]), 1)
        self.assertIsNotNone(
            find_existing_attribute_option_group(
                "Sizes", [{"option": "Large"}, {"option": "Small"}]
            )
        )
        self.assertIsNotNone(
            find_existing_attribute_option_group(
                "Sizes",
                [{"option": "Large"}, {"option": "Small"}, {"option": "Extreme"}],
            )
        )
        self.assertIsNotNone(
            find_existing_attribute_option_group(
                "Sizes",
                [{"option": "Large"}, {"option": "Small"}, {"option": "Humongous"}],
            )
        )
        self.assertIsNotNone(
            find_existing_attribute_option_group(
                "Sizes",
                [
                    {"option": "Large"},
                    {"option": "Small"},
                    {"option": "Humongous"},
                    {"option": "Megalomaniac"},
                ],
            )
        )


@skipIf(settings.OSCARAPI_BLOCK_ADMIN_API_ACCESS, "Admin API is not enabled")
class AdminCategoryApiTest(APITest):
    fixtures = [
        "product",
        "productcategory",
        "productattribute",
        "productclass",
        "productattributevalue",
        "category",
        "attributeoptiongroup",
        "attributeoption",
        "stockrecord",
        "partner",
        "productimage",
    ]

    @mock.patch("oscarapi.utils.download.urlopen")
    def test_create_category_and_ancestors(self, urlopen):
        urlopen.return_value = open(
            join(dirname(__file__), "testdata", "image.jpg"), "rb"
        )

        self.login("admin", "admin")
        self.assertEqual(Category.objects.count(), 1)
        url = reverse(
            "admin-category-child-list",
            kwargs={"breadcrumbs": "this/does/not/exist/yet"},
        )

        self.response = self.post(
            url,
            **{
                "name": "klaas",
                "slug": "blaat",
                "description": "bloep",
                "image": "https://example.com/testdata/image.jpg",
            },
        )

        self.response.assertStatusEqual(201)
        self.assertEqual(Category.objects.count(), 7)

    def test_create_or_update_category_and_ancestors(self):
        self.test_create_category_and_ancestors()  # pylint: disable=no-value-for-parameter
        self.assertEqual(Category.objects.count(), 7)
        url = reverse(
            "admin-category-child-list",
            kwargs={"breadcrumbs": "this/does/not/exist/yet"},
        )

        self.response = self.post(
            url, **{"name": "klaas", "slug": "blaat", "description": "Klak"}
        )

        self.assertEqual(Category.objects.count(), 7)
        self.response.assertStatusEqual(201)
        self.assertEqual(self.response["description"], "Klak")

    @mock.patch("oscarapi.utils.download.urlopen")
    def test_create_root_category(self, urlopen):
        urlopen.return_value = open(
            join(dirname(__file__), "testdata", "image.jpg"),
            "rb",
        )

        self.login("admin", "admin")
        self.assertEqual(Category.objects.count(), 1)

        self.response = self.post(
            "admin-category-list",
            **{
                "name": "blubbie",
                "slug": "blub",
                "description": "brop",
                "image": "https://example.com/testdata/image.jpg",
            },
        )

        self.response.assertStatusEqual(201)
        self.assertEqual(Category.objects.count(), 2)

        # Create category without a slug
        self.response = self.post(
            "admin-category-list",
            **{
                "name": "blubbie blob",
                "description": "brop",
                "image": "https://example.com/testdata/image.jpg",
            },
        )

        self.response.assertStatusEqual(201)
        self.assertEqual(Category.objects.count(), 3)
        self.assertEqual(
            Category.objects.last().slug,
            "blubbie-blob",
            "Category slug not created automatically",
        )

    def test_create_or_update_root_category(self):
        self.test_create_root_category()  # pylint: disable=no-value-for-parameter
        self.assertEqual(Category.objects.count(), 3)

        self.response = self.post(
            "admin-category-list",
            **{"name": "blubbie", "slug": "blub", "description": "Klakaa"},
        )

        self.assertEqual(Category.objects.count(), 3)
        self.response.assertStatusEqual(201)
        self.assertEqual(self.response["description"], "Klakaa")


@skipIf(settings.OSCARAPI_BLOCK_ADMIN_API_ACCESS, "Admin API is not enabled")
class AdminBulkCategoryApiTest(APITest):
    def setUp(self):
        super().setUp()
        self.login("admin", "admin")

    def test_anonymous_cannot_use_bulk_endpoint(self):
        self.client.logout()
        data = [{"data": {"code": "anon", "name": "Anon"}, "children": []}]

        self.response = self.get("admin-category-bulk")
        self.assertIn(self.response.status_code, (401, 403))

        self.response = self.post("admin-category-bulk", manual_data=data)
        self.assertIn(self.response.status_code, (401, 403))
        self.assertFalse(Category.objects.filter(code="anon").exists())

    def test_non_staff_cannot_use_bulk_endpoint(self):
        self.login("nobody", "nobody")
        data = [{"data": {"code": "nobody", "name": "Nobody"}, "children": []}]

        self.response = self.get("admin-category-bulk")
        self.response.assertStatusEqual(403)

        self.response = self.post("admin-category-bulk", manual_data=data)
        self.response.assertStatusEqual(403)
        self.assertFalse(Category.objects.filter(code="nobody").exists())

    def test_deprecated_bulk_url_still_works(self):
        data = [{"data": {"code": "old-url", "name": "Old url"}, "children": []}]

        with self.assertWarns(RemovedInFutureRelease):
            self.response = self.post("category-bulk-deprecated", manual_data=data)
        self.response.assertStatusEqual(200)
        self.assertEqual(self.response.headers["Deprecation"], "true")
        self.assertIn(reverse("admin-category-bulk"), self.response.headers["Link"])
        self.assertTrue(Category.objects.filter(code="old-url").exists())

    def test_deprecated_bulk_url_requires_admin(self):
        data = [{"data": {"code": "old-url", "name": "Old url"}, "children": []}]

        self.client.logout()
        self.response = self.post("category-bulk-deprecated", manual_data=data)
        self.assertIn(self.response.status_code, (401, 403))

        self.login("nobody", "nobody")
        self.response = self.post("category-bulk-deprecated", manual_data=data)
        self.response.assertStatusEqual(403)
        self.assertFalse(Category.objects.filter(code="old-url").exists())

    def test_create_category_tree(self):
        Category.objects.all().delete()
        data = [
            {
                "data": {"code": "henk", "name": "Henk"},
                "children": [
                    {"data": {"code": "klaas", "name": "Klaas"}},
                    {"data": {"code": "klaas2", "name": "Klaas 2"}},
                ],
            },
            {
                "data": {
                    "code": "harrie",
                    "name": "Harrie",
                    "description": "Dit is de description",
                }
            },
        ]

        if OSCAR_VERSION[0] >= 4 and OSCAR_VERSION[1] >= 1:
            long_description = {"long_description": ""}
            exclude_from_menu = {"exclude_from_menu": False}
        else:
            long_description = {}
            exclude_from_menu = {}

        self.response = self.post("admin-category-bulk", manual_data=data)

        self.assertEqual(Category.objects.count(), 4)

        self.assertTrue(Category.objects.filter(name="Henk", code="henk").exists())

        klaas2 = Category.objects.get(code="klaas2")
        self.assertEqual(klaas2.get_parent().code, "henk")
        self.assertEqual(klaas2.depth, 2)
        self.assertEqual(
            Category.dump_bulk(),
            [
                {
                    "data": {
                        "name": "Henk",
                        "code": "henk",
                        "description": "",
                        **long_description,
                        "meta_title": None,
                        "meta_description": None,
                        "image": "",
                        "slug": "henk",
                        "is_public": True,
                        **exclude_from_menu,
                        "ancestors_are_public": True,
                    },
                    "id": 1,
                    "children": [
                        {
                            "data": {
                                "name": "Klaas",
                                "code": "klaas",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "klaas",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 2,
                        },
                        {
                            "data": {
                                "name": "Klaas 2",
                                "code": "klaas2",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "klaas-2",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 3,
                        },
                    ],
                },
                {
                    "data": {
                        "name": "Harrie",
                        "code": "harrie",
                        "description": "Dit is de description",
                        **long_description,
                        "meta_title": None,
                        "meta_description": None,
                        "image": "",
                        "slug": "harrie",
                        "is_public": True,
                        **exclude_from_menu,
                        "ancestors_are_public": True,
                    },
                    "id": 4,
                },
            ],
        )

        data = [
            {
                "data": {"code": "henk", "name": "Henk nieuw"},
                "children": [
                    {"data": {"code": "klaas", "name": "Klaas"}},
                ],
            },
            {
                "data": {
                    "code": "harrie",
                    "name": "Harrie",
                    "description": "Dit is de description",
                }
            },
            {"data": {"code": "klaas2", "name": "Klaas 2"}},
        ]

        self.response = self.post("admin-category-bulk", manual_data=data)

        self.assertTrue(
            Category.objects.filter(name="Henk nieuw", code="henk").exists()
        )

        self.assertEqual(Category.objects.count(), 4)

        klaas2.refresh_from_db()
        self.assertEqual(klaas2.get_parent(), None)
        self.assertEqual(klaas2.depth, 1)

        self.assertEqual(
            Category.dump_bulk(),
            [
                {
                    "data": {
                        "name": "Henk nieuw",
                        "code": "henk",
                        "description": "",
                        **long_description,
                        "meta_title": None,
                        "meta_description": None,
                        "image": "",
                        "slug": "henk",
                        "is_public": True,
                        **exclude_from_menu,
                        "ancestors_are_public": True,
                    },
                    "id": 1,
                    "children": [
                        {
                            "data": {
                                "name": "Klaas",
                                "code": "klaas",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "klaas",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 2,
                        }
                    ],
                },
                {
                    "data": {
                        "name": "Harrie",
                        "code": "harrie",
                        "description": "Dit is de description",
                        **long_description,
                        "meta_title": None,
                        "meta_description": None,
                        "image": "",
                        "slug": "harrie",
                        "is_public": True,
                        **exclude_from_menu,
                        "ancestors_are_public": True,
                    },
                    "id": 4,
                },
                {
                    "data": {
                        "name": "Klaas 2",
                        "code": "klaas2",
                        "description": "",
                        **long_description,
                        "meta_title": None,
                        "meta_description": None,
                        "image": "",
                        "slug": "klaas-2",
                        "is_public": True,
                        **exclude_from_menu,
                        "ancestors_are_public": True,
                    },
                    "id": 3,
                },
            ],
        )

        data = [
            {
                "data": {
                    "code": "harrie",
                    "name": "Harrie",
                    "description": "Dit is de description",
                }
            },
            {
                "data": {"code": "henk", "name": "Henk nieuw"},
                "children": [
                    {"data": {"code": "klaas", "name": "Klaas"}},
                    {"data": {"code": "klaas2", "name": "Klaas 2"}},
                ],
            },
        ]

        self.response = self.post("admin-category-bulk", manual_data=data)

        self.assertTrue(
            Category.objects.filter(name="Henk nieuw", code="henk").exists()
        )

        self.assertEqual(Category.objects.count(), 4)

        klaas2.refresh_from_db()
        self.assertEqual(klaas2.get_parent().code, "henk")
        self.assertEqual(klaas2.depth, 2)

        self.assertEqual(
            Category.dump_bulk(),
            [
                {
                    "data": {
                        "name": "Harrie",
                        "code": "harrie",
                        "description": "Dit is de description",
                        **long_description,
                        "meta_title": None,
                        "meta_description": None,
                        "image": "",
                        "slug": "harrie",
                        "is_public": True,
                        **exclude_from_menu,
                        "ancestors_are_public": True,
                    },
                    "id": 4,
                },
                {
                    "data": {
                        "name": "Henk nieuw",
                        "code": "henk",
                        "description": "",
                        **long_description,
                        "meta_title": None,
                        "meta_description": None,
                        "image": "",
                        "slug": "henk",
                        "is_public": True,
                        **exclude_from_menu,
                        "ancestors_are_public": True,
                    },
                    "id": 1,
                    "children": [
                        {
                            "data": {
                                "name": "Klaas",
                                "code": "klaas",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "klaas",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 2,
                        },
                        {
                            "data": {
                                "name": "Klaas 2",
                                "code": "klaas2",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "klaas-2",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 3,
                        },
                    ],
                },
            ],
        )

    def test_crazy_stuff(self):
        Category.objects.all().delete()
        data = [
            {
                "data": {"code": "henk", "name": "Henk"},
                "children": [
                    {"data": {"code": "klaas", "name": "Klaas"}},
                    {"data": {"code": "klaas2", "name": "Klaas 2"}},
                    {"data": {"code": "klaas3", "name": "Klaas 3"}},
                    {"data": {"code": "klaas4", "name": "Klaas 4"}},
                    {"data": {"code": "klaas5", "name": "Klaas 5"}},
                    {"data": {"code": "klaas6", "name": "Klaas 6"}},
                ],
            },
            {
                "data": {
                    "code": "harrie",
                    "name": "Harrie",
                    "description": "Dit is de description",
                },
                "children": [
                    {"data": {"code": "koe", "name": "Koe"}},
                    {"data": {"code": "koe2", "name": "Koe 2"}},
                    {"data": {"code": "koe3", "name": "Koe 3"}},
                    {"data": {"code": "koe4", "name": "Koe 4"}},
                    {"data": {"code": "koe5", "name": "Koe 5"}},
                    {"data": {"code": "koe6", "name": "Koe 6"}},
                ],
            },
        ]

        if OSCAR_VERSION[0] >= 4 and OSCAR_VERSION[1] >= 1:
            long_description = {"long_description": ""}
            exclude_from_menu = {"exclude_from_menu": False}
        else:
            long_description = {}
            exclude_from_menu = {}

        self.response = self.post("admin-category-bulk", manual_data=data)

        self.assertEqual(Category.objects.count(), 14)

        self.assertEqual(
            Category.dump_bulk(),
            [
                {
                    "data": {
                        "name": "Henk",
                        "code": "henk",
                        "description": "",
                        **long_description,
                        "meta_title": None,
                        "meta_description": None,
                        "image": "",
                        "slug": "henk",
                        "is_public": True,
                        **exclude_from_menu,
                        "ancestors_are_public": True,
                    },
                    "id": 1,
                    "children": [
                        {
                            "data": {
                                "name": "Klaas",
                                "code": "klaas",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "klaas",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 2,
                        },
                        {
                            "data": {
                                "name": "Klaas 2",
                                "code": "klaas2",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "klaas-2",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 3,
                        },
                        {
                            "data": {
                                "name": "Klaas 3",
                                "code": "klaas3",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "klaas-3",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 4,
                        },
                        {
                            "data": {
                                "name": "Klaas 4",
                                "code": "klaas4",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "klaas-4",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 5,
                        },
                        {
                            "data": {
                                "name": "Klaas 5",
                                "code": "klaas5",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "klaas-5",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 6,
                        },
                        {
                            "data": {
                                "name": "Klaas 6",
                                "code": "klaas6",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "klaas-6",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 7,
                        },
                    ],
                },
                {
                    "data": {
                        "name": "Harrie",
                        "code": "harrie",
                        "description": "Dit is de description",
                        **long_description,
                        "meta_title": None,
                        "meta_description": None,
                        "image": "",
                        "slug": "harrie",
                        "is_public": True,
                        **exclude_from_menu,
                        "ancestors_are_public": True,
                    },
                    "id": 8,
                    "children": [
                        {
                            "data": {
                                "name": "Koe",
                                "code": "koe",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "koe",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 9,
                        },
                        {
                            "data": {
                                "name": "Koe 2",
                                "code": "koe2",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "koe-2",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 10,
                        },
                        {
                            "data": {
                                "name": "Koe 3",
                                "code": "koe3",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "koe-3",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 11,
                        },
                        {
                            "data": {
                                "name": "Koe 4",
                                "code": "koe4",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "koe-4",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 12,
                        },
                        {
                            "data": {
                                "name": "Koe 5",
                                "code": "koe5",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "koe-5",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 13,
                        },
                        {
                            "data": {
                                "name": "Koe 6",
                                "code": "koe6",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "koe-6",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 14,
                        },
                    ],
                },
            ],
        )

        data = [
            {
                "data": {"code": "nieuwe1", "name": "Nieuwe 1"},
                "children": [
                    {"data": {"code": "klaas", "name": "Klaas"}},
                    {"data": {"code": "klaas2", "name": "Klaas 2"}},
                ],
            },
            {
                "data": {"code": "nieuwe2", "name": "Nieuwe 2"},
                "children": [
                    {"data": {"code": "klaas3", "name": "Klaas 3"}},
                    {"data": {"code": "klaas4", "name": "Klaas 4"}},
                ],
            },
            {
                "data": {"code": "nieuwe3", "name": "Nieuwe 3"},
                "children": [
                    {"data": {"code": "klaas5", "name": "Klaas 5"}},
                    {"data": {"code": "klaas6", "name": "Klaas 6"}},
                ],
            },
            {
                "data": {"code": "gekke1", "name": "Gekke 1"},
                "children": [
                    {"data": {"code": "koe", "name": "Koe"}},
                    {"data": {"code": "koe2", "name": "Koe 2"}},
                ],
            },
            {
                "data": {"code": "gekke2", "name": "Gekke 2"},
                "children": [
                    {"data": {"code": "koe3", "name": "Koe 3"}},
                    {"data": {"code": "koe4", "name": "Koe 4"}},
                ],
            },
            {
                "data": {"code": "gekke3", "name": "Gekke 3"},
                "children": [
                    {"data": {"code": "koe5", "name": "Koe 5"}},
                    {"data": {"code": "koe6", "name": "Koe 6"}},
                ],
            },
        ]

        self.response = self.post("admin-category-bulk", manual_data=data)

        self.assertEqual(Category.objects.count(), 20)

        self.assertEqual(
            Category.dump_bulk(),
            [
                {
                    "data": {
                        "name": "Henk",
                        "code": "henk",
                        "description": "",
                        **long_description,
                        "meta_title": None,
                        "meta_description": None,
                        "image": "",
                        "slug": "henk",
                        "is_public": True,
                        **exclude_from_menu,
                        "ancestors_are_public": True,
                    },
                    "id": 1,
                },
                {
                    "data": {
                        "name": "Harrie",
                        "code": "harrie",
                        "description": "Dit is de description",
                        **long_description,
                        "meta_title": None,
                        "meta_description": None,
                        "image": "",
                        "slug": "harrie",
                        "is_public": True,
                        **exclude_from_menu,
                        "ancestors_are_public": True,
                    },
                    "id": 8,
                },
                {
                    "data": {
                        "name": "Nieuwe 1",
                        "code": "nieuwe1",
                        "description": "",
                        **long_description,
                        "meta_title": None,
                        "meta_description": None,
                        "image": "",
                        "slug": "nieuwe-1",
                        "is_public": True,
                        **exclude_from_menu,
                        "ancestors_are_public": True,
                    },
                    "id": 15,
                    "children": [
                        {
                            "data": {
                                "name": "Klaas",
                                "code": "klaas",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "klaas",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 2,
                        },
                        {
                            "data": {
                                "name": "Klaas 2",
                                "code": "klaas2",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "klaas-2",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 3,
                        },
                    ],
                },
                {
                    "data": {
                        "name": "Nieuwe 2",
                        "code": "nieuwe2",
                        "description": "",
                        **long_description,
                        "meta_title": None,
                        "meta_description": None,
                        "image": "",
                        "slug": "nieuwe-2",
                        "is_public": True,
                        **exclude_from_menu,
                        "ancestors_are_public": True,
                    },
                    "id": 16,
                    "children": [
                        {
                            "data": {
                                "name": "Klaas 3",
                                "code": "klaas3",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "klaas-3",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 4,
                        },
                        {
                            "data": {
                                "name": "Klaas 4",
                                "code": "klaas4",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "klaas-4",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 5,
                        },
                    ],
                },
                {
                    "data": {
                        "name": "Nieuwe 3",
                        "code": "nieuwe3",
                        "description": "",
                        **long_description,
                        "meta_title": None,
                        "meta_description": None,
                        "image": "",
                        "slug": "nieuwe-3",
                        "is_public": True,
                        **exclude_from_menu,
                        "ancestors_are_public": True,
                    },
                    "id": 17,
                    "children": [
                        {
                            "data": {
                                "name": "Klaas 5",
                                "code": "klaas5",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "klaas-5",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 6,
                        },
                        {
                            "data": {
                                "name": "Klaas 6",
                                "code": "klaas6",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "klaas-6",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 7,
                        },
                    ],
                },
                {
                    "data": {
                        "name": "Gekke 1",
                        "code": "gekke1",
                        "description": "",
                        **long_description,
                        "meta_title": None,
                        "meta_description": None,
                        "image": "",
                        "slug": "gekke-1",
                        "is_public": True,
                        **exclude_from_menu,
                        "ancestors_are_public": True,
                    },
                    "id": 18,
                    "children": [
                        {
                            "data": {
                                "name": "Koe",
                                "code": "koe",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "koe",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 9,
                        },
                        {
                            "data": {
                                "name": "Koe 2",
                                "code": "koe2",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "koe-2",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 10,
                        },
                    ],
                },
                {
                    "data": {
                        "name": "Gekke 2",
                        "code": "gekke2",
                        "description": "",
                        **long_description,
                        "meta_title": None,
                        "meta_description": None,
                        "image": "",
                        "slug": "gekke-2",
                        "is_public": True,
                        **exclude_from_menu,
                        "ancestors_are_public": True,
                    },
                    "id": 19,
                    "children": [
                        {
                            "data": {
                                "name": "Koe 3",
                                "code": "koe3",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "koe-3",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 11,
                        },
                        {
                            "data": {
                                "name": "Koe 4",
                                "code": "koe4",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "koe-4",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 12,
                        },
                    ],
                },
                {
                    "data": {
                        "name": "Gekke 3",
                        "code": "gekke3",
                        "description": "",
                        **long_description,
                        "meta_title": None,
                        "meta_description": None,
                        "image": "",
                        "slug": "gekke-3",
                        "is_public": True,
                        **exclude_from_menu,
                        "ancestors_are_public": True,
                    },
                    "id": 20,
                    "children": [
                        {
                            "data": {
                                "name": "Koe 5",
                                "code": "koe5",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "koe-5",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 13,
                        },
                        {
                            "data": {
                                "name": "Koe 6",
                                "code": "koe6",
                                "description": "",
                                **long_description,
                                "meta_title": None,
                                "meta_description": None,
                                "image": "",
                                "slug": "koe-6",
                                "is_public": True,
                                **exclude_from_menu,
                                "ancestors_are_public": True,
                            },
                            "id": 14,
                        },
                    ],
                },
            ],
        )
