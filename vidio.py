#!/usr/bin/env python3

import base64
import hashlib
import hmac
import json
import random
import string
import time
import uuid

import requests
from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad


PROXY = "http://9bf38f79a4ea30fe58c0__cr.id:72240836b049172b@gw.dataimpulse.com:823"


class NdkConfig:
    KEY = b"4700000000000000"
    IV = bytes(16)

    BLOBS = {
        "symmetric_key": "w4kJuN84xSBM7yesHwY3ESgae3tpuFVscabaxhJKBamwMPfq77d2kUlo02bvXQLz",
        "signature_key_id": "515XL1RAgKPP5aSqphkTvQ==",
        "api_auth": "TrsPXJOG04QW4lLHhx8tJ7HpUMrnN+WWLa/cBcyuX9TgjsF03+FcGrwwLJM+ucaL",
    }

    def __init__(self):
        self.symmetric_key = base64.b64decode(self._decrypt(self.BLOBS["symmetric_key"]))
        self.signature_key_id = self._decrypt(self.BLOBS["signature_key_id"])
        self.api_auth = self._decrypt(self.BLOBS["api_auth"])

    def _decrypt(self, blob: str) -> str:
        data = base64.b64decode(blob)
        cipher = AES.new(self.KEY, AES.MODE_CBC, self.IV)
        return unpad(cipher.decrypt(data), 16).decode("utf-8")


class Encryptor:
    def __init__(self, key: bytes, key_id: str):
        self.key = key
        self.key_id = key_id

    def process(self, payload: str) -> tuple[str, str]:
        nonce = self._nonce()
        cipher = AES.new(self.key, AES.MODE_GCM, nonce=nonce, mac_len=16)
        ct, tag = cipher.encrypt_and_digest(payload.encode())
        encrypted = base64.b64encode(ct + tag + nonce).decode()

        inner_key = hmac.new(self.key, nonce.decode().encode(), hashlib.sha256).digest()
        sig = base64.b64encode(
            hmac.new(inner_key, payload.encode(), hashlib.sha256).digest()
        ).decode()
        nonce_b64 = base64.b64encode(nonce).decode()
        signature = f'keyId="{self.key_id}",signature="{nonce_b64[:-1]}{sig}{nonce_b64[-1]}"'

        return encrypted, signature

    @staticmethod
    def _nonce() -> bytes:
        chars = string.digits + string.ascii_lowercase + string.ascii_uppercase
        return "".join(random.choice(chars) for _ in range(12)).encode()


class VidioTV:
    BASE = "https://api.vidio.com"
    AGENT = "tcl"

    HEADERS = {
        "referer": "androidtv-app://com.vidio.android.tv",
        "x-api-platform": "tv-android",
        "user-agent": "tv-android/2.7.1 (470)",
        "x-api-app-info": "tv-android/16/2.7.1-470",
        "accept-language": "id",
        "accept-encoding": "gzip",
    }

    def __init__(self, session: requests.Session, ndk: NdkConfig):
        self.session = session
        self.ndk = ndk
        self.encryptor = Encryptor(ndk.symmetric_key, ndk.signature_key_id)
        self.visitor = str(uuid.uuid4())
        self.token = None
        self.email = None
        self.access_token = None

    def _headers(self, **extra) -> dict:
        h = {**self.HEADERS, "x-api-auth": self.ndk.api_auth, "x-visitor-id": self.visitor}
        if self.token:
            h["x-user-email"] = self.email
            h["x-user-token"] = self.token
            h["x-authorization"] = self.access_token
        h.update(extra)
        return h

    def partner_auth(self) -> dict:
        unique_id = "".join(f"{random.randint(0, 255):02x}" for _ in range(8))
        raw = json.dumps({"unique_id": unique_id, "partner_agent": self.AGENT}, separators=(",", ":"))
        encrypted, signature = self.encryptor.process(raw)
        body = json.dumps({"data": encrypted}, separators=(",", ":"))

        resp = self.session.post(
            f"{self.BASE}/api/partner/auth",
            data=body,
            headers=self._headers(signature=signature, **{"content-type": "application/json; charset=UTF-8"}),
            timeout=15,
        )
        data = resp.json()
        self.token = data["auth"]["authentication_token"]
        self.email = data["auth"]["email"]
        self.access_token = data["auth_tokens"]["access_token"]
        return data

    def get_code(self) -> int:
        resp = self.session.get(f"{self.BASE}/api/tv/code", headers=self._headers(), timeout=15)
        return resp.json()["code"]

    def verify_code(self, code: int) -> dict:
        resp = self.session.post(
            f"{self.BASE}/api/tv/verify_code",
            data=f"code={code}",
            headers=self._headers(**{"content-type": "application/x-www-form-urlencoded"}),
            timeout=15,
        )
        return {"status": resp.status_code, "body": resp.json() if resp.text else {}}

    def poll_verify(self, code: int, interval: int = 3, timeout: int = 30) -> dict:
        start = time.time()
        while time.time() - start < timeout:
            result = self.verify_code(code)
            if result["status"] == 200:
                return result["body"]
            time.sleep(interval)
        return {}


class VidioPhone:
    BASE = "https://api.vidio.com"
    CONSENT_UUID = "35c8a3c9-fcaa-41af-b645-e1d2cb68ad47"

    HEADERS = {
        "referer": "android-app://com.vidio.android",
        "x-api-platform": "app-android",
        "user-agent": "vidioandroid/7.25.11-ca8d861c29 (3191811)",
        "x-api-app-info": "android/16/7.25.11-ca8d861c29-3191811",
        "accept-language": "id",
        "accept-encoding": "gzip",
    }

    def __init__(self, session: requests.Session, ndk: NdkConfig):
        self.session = session
        self.ndk = ndk
        self.visitor = str(uuid.uuid4())
        self.token = None
        self.email = None
        self.access_token = None

    def _headers(self, **extra) -> dict:
        h = {**self.HEADERS, "x-api-auth": self.ndk.api_auth, "x-visitor-id": self.visitor}
        if self.token:
            h["x-user-email"] = self.email
            h["x-user-token"] = self.token
            h["x-authorization"] = self.access_token
        h.update(extra)
        return h

    def register(self, email: str, password: str) -> dict:
        headers = self._headers(**{"content-type": "application/x-www-form-urlencoded"})
        body = f"email={email}&password={password}"

        resp = self.session.post(
            f"{self.BASE}/api/register",
            params={"check_user_consent": "true"},
            data=body,
            headers=headers,
            timeout=15,
        )

        if resp.status_code == 403:
            data = resp.json()
            self._accept_consent(data.get("consent_uuid", self.CONSENT_UUID))
            resp = self.session.post(
                f"{self.BASE}/api/register",
                params={"check_user_consent": "true"},
                data=body,
                headers=headers,
                timeout=15,
            )

        data = resp.json()
        self.token = data["auth"]["authentication_token"]
        self.email = data["auth"]["email"]
        self.access_token = data.get("auth_tokens", {}).get("access_token", "")
        return data

    def _accept_consent(self, consent_uuid: str):
        body = json.dumps({
            "data": {
                "type": "user_consent_acceptance",
                "attributes": {"consent_uuid": consent_uuid},
            }
        })
        self.session.post(
            f"{self.BASE}/users/consent",
            data=body,
            headers=self._headers(
                **{"content-type": "application/vnd.api+json", "accept": "application/json"}
            ),
            timeout=15,
        )

    def tv_login(self, code: int) -> dict:
        resp = self.session.post(
            f"{self.BASE}/api/tv/login",
            data=f"code={code}",
            headers=self._headers(**{"content-type": "application/x-www-form-urlencoded"}),
            timeout=15,
        )
        return resp.json()


class VidioPlatinum:
    def __init__(self, proxy: str = None):
        self.session = requests.Session()
        if proxy:
            self.session.proxies = {"http": proxy, "https": proxy}
        self.ndk = NdkConfig()

    def generate(self, email: str = None, password: str = "Vidio2026!") -> dict:
        if not email:
            rand = "".join(random.choice(string.ascii_lowercase) for _ in range(8))
            email = f"{rand}{random.randint(100, 999)}@gmail.com"

        tv = VidioTV(self.session, self.ndk)
        phone = VidioPhone(self.session, self.ndk)

        print("[1] Partner Auth...", end=" ", flush=True)
        auth = tv.partner_auth()
        print(f"OK (uid: {auth['auth']['uid']})")

        print("[2] Get TV Code...", end=" ", flush=True)
        code = tv.get_code()
        print(f"{code}")

        print("[3] Verify (waiting)...", end=" ", flush=True)
        pre = tv.verify_code(code)
        print(f"[{pre['status']}]")

        print(f"[4] Register {email}...", end=" ", flush=True)
        phone.register(email, password)
        print("OK")

        print("[5] TV Login (merge)...", end=" ", flush=True)
        merge = phone.tv_login(code)
        print(f"{json.dumps(merge)}")

        print("[6] Verify (confirm)...", end=" ", flush=True)
        confirm = tv.verify_code(code)
        print(f"[{confirm['status']}]")

        return {
            "email": email,
            "password": password,
            "uid": auth["auth"]["uid"],
            "subscription": auth["subscription_created"],
            "access_token": auth["auth_tokens"]["access_token"],
            "refresh_token": auth["auth_tokens"]["refresh_token"],
            "expires": auth["auth_tokens"]["access_token_expires_at"],
        }


if __name__ == "__main__":
    v = VidioPlatinum(proxy=PROXY)
    result = v.generate()

    print()
    print(f"Email: {result['email']}")
    print(f"Password: {result['password']}")
    print(f"UID: {result['uid']}")
    print(f"Subscription: {result['subscription']}")
    print(f"Access Token: {result['access_token']}")
    print(f"Expires: {result['expires']}")
