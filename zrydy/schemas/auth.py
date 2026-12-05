from dataclasses import dataclass


@dataclass(frozen=True)
class SignupData:
    full_name: str
    username: str
    email: str
    password: str

    @classmethod
    def from_form(cls, form):
        data = cls(
            full_name=form.get("full_name", "").strip(),
            username=form.get("username", "").strip().lower(),
            email=form.get("email", "").strip().lower(),
            password=form.get("password", ""),
        )
        if not data.full_name or not data.username or not data.email or not data.password:
            raise ValueError("Please fill in all fields.")
        if data.password != form.get("confirm_password", ""):
            raise ValueError("Passwords do not match.")
        if len(data.password) < 12:
            raise ValueError("Choose a password with at least 12 characters.")
        return data


@dataclass(frozen=True)
class PasswordResetData:
    password: str

    @classmethod
    def from_form(cls, form):
        password = form.get("new_password", "")
        if len(password) < 12:
            raise ValueError("Choose a password with at least 12 characters.")
        if password != form.get("confirm_password", ""):
            raise ValueError("Passwords do not match.")
        return cls(password=password)
