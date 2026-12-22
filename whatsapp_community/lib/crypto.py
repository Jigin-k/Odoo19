# -*- coding: utf-8 -*-
"""Fernet-based at-rest encryption for account secrets (access token, app secret).

The key is stored as a system parameter, generated on first use. Never
displayed or exported: values pass through this module in memory only.
"""
from cryptography.fernet import Fernet, InvalidToken

PARAM = "wacloud.fernet_key"


def _get_key(env):
    icp = env["ir.config_parameter"].sudo()
    key = icp.get_param(PARAM)
    if not key:
        key = Fernet.generate_key().decode()
        icp.set_param(PARAM, key)
    return key.encode()


def encrypt(env, plaintext):
    if not plaintext:
        return False
    return Fernet(_get_key(env)).encrypt(plaintext.encode()).decode()


def decrypt(env, token):
    if not token:
        return ""
    try:
        return Fernet(_get_key(env)).decrypt(token.encode()).decode()
    except InvalidToken:
        return ""
