from pydantic import BaseModel, EmailStr, Field


class SignupIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    shop_name: str = Field(min_length=1, max_length=160)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=1, max_length=128)


class ForgotPasswordIn(BaseModel):
    email: EmailStr


class ResetPasswordIn(BaseModel):
    token: str = Field(min_length=10, max_length=256)
    new_password: str = Field(min_length=1, max_length=128)


class TwoFactorCodeIn(BaseModel):
    code: str = Field(min_length=4, max_length=20)


class TwoFactorSetupIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)


class TwoFactorDisableIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    code: str = Field(min_length=4, max_length=20)
