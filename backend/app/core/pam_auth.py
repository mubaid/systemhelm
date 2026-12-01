import pamela


def authenticate_user(username: str, password: str) -> bool:
    try:
        pamela.authenticate(username, password, service="systemhelm")
        return True
    except pamela.PAMError:
        return False
