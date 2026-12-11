import json
import logging
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings

logger = logging.getLogger(__name__)


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, request, file_pointer, code, message, headers, new_url):
        return None


class SSLCommerzError(Exception):
    pass


class SSLCommerzCommunicationError(SSLCommerzError):
    pass


class SSLCommerzSessionRejected(SSLCommerzError):
    pass


class SSLCommerzResponseError(SSLCommerzError):
    pass


def validate_public_site_url():
    site_url = settings.PUBLIC_SITE_URL
    parsed_url = urlsplit(site_url)
    try:
        port = parsed_url.port
    except ValueError as error:
        raise SSLCommerzError(
            "PUBLIC_SITE_URL must be a public HTTPS origin for online payments."
        ) from error
    if (
        parsed_url.scheme != "https"
        or not parsed_url.hostname
        or port == 0
        or parsed_url.path not in ("", "/")
        or parsed_url.query
        or parsed_url.fragment
        or parsed_url.username
        or parsed_url.password
    ):
        raise SSLCommerzError(
            "PUBLIC_SITE_URL must be a public HTTPS origin for online payments."
        )
    return site_url


def _configuration():
    store_id = settings.SSLCOMMERZ_STORE_ID
    store_passwd = settings.SSLCOMMERZ_STORE_PASSWD
    if not store_id or not store_passwd:
        raise SSLCommerzError("SSLCommerz credentials are not configured.")
    validate_public_site_url()
    if not settings.SSLCOMMERZ_SANDBOX and settings.DEBUG:
        raise SSLCommerzError("Live payments cannot be initiated with DEBUG enabled.")

    base_url = (
        "https://sandbox.sslcommerz.com"
        if settings.SSLCOMMERZ_SANDBOX
        else "https://securepay.sslcommerz.com"
    )
    return store_id, store_passwd, base_url


def validate_configuration():
    _configuration()


def _request_json(url, data=None):
    request = Request(
        url,
        data=urlencode(data).encode() if data is not None else None,
        headers={"Accept": "application/json"},
    )
    try:
        opener = build_opener(_NoRedirectHandler)
        with opener.open(request, timeout=10) as response:
            result = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as error:
        logger.warning(
            "SSLCommerz request failed (%s).",
            type(error).__name__,
        )
        raise SSLCommerzCommunicationError(
            "Could not communicate with SSLCommerz. Please try again."
        ) from error

    if not isinstance(result, (dict, list)):
        raise SSLCommerzResponseError("SSLCommerz returned an invalid response.")
    return result


def create_session(parameters):
    store_id, store_passwd, base_url = _configuration()
    result = _request_json(
        f"{base_url}/gwprocess/v4/api.php",
        {
            **parameters,
            "store_id": store_id,
            "store_passwd": store_passwd,
            "format": "json",
        },
    )
    if not isinstance(result, dict) or result.get("status") != "SUCCESS":
        raise SSLCommerzSessionRejected(
            "SSLCommerz could not start this payment. You may try again."
        )

    checkout_url = result.get("GatewayPageURL")
    if not isinstance(checkout_url, str):
        raise SSLCommerzResponseError(
            "SSLCommerz returned an invalid checkout address."
        )
    parsed_url = urlsplit(checkout_url or "")
    expected_host = urlsplit(base_url).hostname
    if (
        parsed_url.scheme != "https"
        or parsed_url.hostname != expected_host
        or parsed_url.netloc.lower() not in (expected_host, f"{expected_host}:443")
        or parsed_url.username
        or parsed_url.password
        or parsed_url.fragment
        or not parsed_url.path
    ):
        raise SSLCommerzResponseError(
            "SSLCommerz returned an invalid checkout address."
        )
    return result


def validate_transaction(validation_id):
    store_id, store_passwd, base_url = _configuration()
    query = urlencode(
        {
            "val_id": validation_id,
            "store_id": store_id,
            "store_passwd": store_passwd,
            "format": "json",
        }
    )
    result = _request_json(f"{base_url}/validator/api/validationserverAPI.php?{query}")
    if not isinstance(result, dict):
        raise SSLCommerzResponseError(
            "SSLCommerz returned an invalid validation response."
        )
    return result


def query_transaction(transaction_id):
    store_id, store_passwd, base_url = _configuration()
    query = urlencode(
        {
            "tran_id": transaction_id,
            "store_id": store_id,
            "store_passwd": store_passwd,
            "format": "json",
        }
    )
    result = _request_json(
        f"{base_url}/validator/api/merchantTransIDvalidationAPI.php?{query}"
    )
    if isinstance(result, list):
        matching_results = [
            item
            for item in result
            if isinstance(item, dict) and item.get("tran_id") == transaction_id
        ]
        if len(matching_results) != 1:
            raise SSLCommerzResponseError(
                "SSLCommerz could not confirm this transaction."
            )
        return matching_results[0]
    if not isinstance(result, dict):
        raise SSLCommerzResponseError(
            "SSLCommerz returned an invalid transaction response."
        )
    return result


def initiate_refund(
    bank_transaction_id,
    refund_transaction_id,
    amount,
    remarks,
):
    store_id, store_passwd, base_url = _configuration()
    query = urlencode(
        {
            "bank_tran_id": bank_transaction_id,
            "refund_trans_id": refund_transaction_id,
            "refund_amount": amount,
            "refund_remarks": remarks,
            "store_id": store_id,
            "store_passwd": store_passwd,
            "v": "1",
            "format": "json",
        }
    )
    result = _request_json(
        f"{base_url}/validator/api/merchantTransIDvalidationAPI.php?{query}"
    )
    if not isinstance(result, dict):
        raise SSLCommerzResponseError("SSLCommerz returned an invalid refund response.")
    return result


def query_refund(refund_reference_id):
    store_id, store_passwd, base_url = _configuration()
    query = urlencode(
        {
            "refund_ref_id": refund_reference_id,
            "store_id": store_id,
            "store_passwd": store_passwd,
            "format": "json",
        }
    )
    result = _request_json(
        f"{base_url}/validator/api/merchantTransIDvalidationAPI.php?{query}"
    )
    if not isinstance(result, dict):
        raise SSLCommerzResponseError(
            "SSLCommerz returned an invalid refund status response."
        )
    return result
