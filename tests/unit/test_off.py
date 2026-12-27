import re

import pytest
import requests

from robotoff import off
from robotoff.off import OFFAuthentication, get_product_type, get_source_from_url
from robotoff.types import ProductIdentifier, ServerType


@pytest.mark.parametrize(
    "url,output",
    [
        (
            "https://static.openfoodfacts.org/images/products/359/671/046/5248/3.jpg",
            "/359/671/046/5248/3.jpg",
        ),
        (
            "https://static.openfoodfacts.org/images/products/2520549/1.jpg",
            "/2520549/1.jpg",
        ),
        (
            "https://static.openfoodfacts.org/images/products/2520549/1.json",
            "/2520549/1.jpg",
        ),
    ],
)
def test_get_source_from_url(url: str, output: str):
    assert get_source_from_url(url) == output


class TestGetProductType:
    def test_get_product_type_no_type_switch(self, requests_mock):
        barcode = "3596710465248"
        requests_mock.get(
            f"https://world.openfoodfacts.net/api/v3.4/product/{barcode}?fields=product_type",
            json={"product": {"product_type": "food"}, "status": "success"},
        )
        new_product_type = get_product_type(
            ProductIdentifier(barcode=barcode, server_type=ServerType.off)
        )
        assert new_product_type == "food"

    def test_get_product_type_product_does_not_exist(self, requests_mock):
        barcode = "3596710465248"
        requests_mock.get(
            f"https://world.openfoodfacts.net/api/v3.4/product/{barcode}?fields=product_type",
            json={
                "errors": [
                    {
                        "field": {"id": "code", "value": barcode},
                        "impact": {
                            "id": "failure",
                            "lc_name": "Failure",
                            "name": "Failure",
                        },
                        "message": {
                            "id": "product_not_found",
                            "lc_name": "",
                            "name": "",
                        },
                    }
                ],
                "status": "failure",
            },
            status_code=404,
        )
        new_product_type = get_product_type(
            ProductIdentifier(barcode=barcode, server_type=ServerType.off)
        )
        assert new_product_type is None

    def test_get_product_type_product_type_switch(self, requests_mock):
        barcode = "3596710465248"
        requests_mock.get(
            f"https://world.openfoodfacts.net/api/v3.4/product/{barcode}?fields=product_type",
            json={
                "errors": [
                    {
                        "field": {"id": "product_type", "value": "beauty"},
                        "impact": {
                            "id": "failure",
                            "lc_name": "Failure",
                            "name": "Failure",
                        },
                        "message": {
                            "id": "product_found_with_a_different_product_type",
                            "lc_name": "",
                            "name": "",
                        },
                    }
                ],
                "status": "failure",
            },
            status_code=404,
        )
        new_product_type = get_product_type(
            ProductIdentifier(barcode=barcode, server_type=ServerType.off)
        )
        assert new_product_type == "beauty"

    def test_get_product_type_http_500_error(self, requests_mock):
        barcode = "3596710465248"
        requests_mock.get(
            f"https://world.openfoodfacts.net/api/v3.4/product/{barcode}?fields=product_type",
            text="Internal Server Error",
            status_code=500,
        )

        with pytest.raises(
            RuntimeError,
            match=re.escape(
                "Unable to get product type (non-200/404 status code): 500, Internal Server Error"
            ),
        ):
            get_product_type(
                ProductIdentifier(barcode=barcode, server_type=ServerType.off)
            )

    def test_get_product_type_timeout(self, requests_mock):
        barcode = "3596710465248"
        requests_mock.get(
            f"https://world.openfoodfacts.net/api/v3.4/product/{barcode}?fields=product_type",
            exc=requests.exceptions.Timeout,
        )

        with pytest.raises(
            RuntimeError,
            match=re.escape("Unable to get product type: error during HTTP request: "),
        ):
            get_product_type(
                ProductIdentifier(barcode=barcode, server_type=ServerType.off)
            )


class TestDeleteImage:
    def test_delete_image_includes_username_password_in_form_data(self, mocker):
        response = mocker.MagicMock()
        response.json.return_value = {"status": "ok"}
        mock_post = mocker.patch.object(off.http_session, "post", return_value=response)

        off.delete_image(
            ProductIdentifier(barcode="3017620422003", server_type=ServerType.off),
            "1",
            OFFAuthentication(username="alice", password="secret"),
        )

        kwargs = mock_post.call_args.kwargs
        assert kwargs["cookies"] is None
        assert kwargs["files"]["user_id"] == (None, "alice")
        assert kwargs["files"]["password"] == (None, "secret")
        assert kwargs["files"]["code"] == (None, "3017620422003")
        assert kwargs["files"]["imgids"] == (None, "1")
        assert kwargs["files"]["move_to_override"] == (None, "trash")

    def test_delete_image_uses_session_cookie_without_credentials(self, mocker):
        response = mocker.MagicMock()
        response.json.return_value = {"status": "ok"}
        mock_post = mocker.patch.object(off.http_session, "post", return_value=response)

        off.delete_image(
            ProductIdentifier(barcode="3017620422003", server_type=ServerType.off),
            "1",
            OFFAuthentication(
                username="alice", password="secret", session_cookie="sess-token"
            ),
        )

        kwargs = mock_post.call_args.kwargs
        assert kwargs["cookies"] == {"session": "sess-token"}
        assert "user_id" not in kwargs["files"]
        assert "password" not in kwargs["files"]
