from typing import TYPE_CHECKING
from uuid import UUID

from app.core.exceptions import (
    ConflictException,
    ForbiddenException,
    NotFoundException,
    BadRequestException,
)

from app.db.unit_of_work import UnitOfWork

from app.modules.auth.schemas import (
    RegisterRequest,
    LoginRequest,
    TokenResponse,
    RefreshTokenRequest,
    MeResponse,
    UpdateProfilePayload,
    ChangePasswordPayload,
)

from app.modules.user.models import User

if TYPE_CHECKING:
    from app.modules.auth.google import GoogleProfile
from app.modules.user.repository import UserRepository

from app.shared.enums.user import UserStatus

from app.shared.security.password import (
    hash_password,
    verify_password,
)

from app.shared.security.jwt import (
    create_access_token,
    create_refresh_token,
    verify_refresh_token,
)



class AuthService:


    def __init__(
        self,
        repository: UserRepository,
        uow: UnitOfWork,
    ):

        self.repository = repository
        self.uow = uow


    def _audit_login(self, success: bool, email: str | None, user_id=None, *, method: str = "password",
                     reason: str | None = None) -> None:
        """Sign-in event in its own transaction; never blocks the sign-in (fail-open)."""
        from app.modules.audit.writer import record_login

        record_login(self.repository.db.get_bind(), success=success, email=email, user_id=user_id,
                     method=method, reason=reason)



    # --------------------------------------------------
    # REGISTER
    # --------------------------------------------------

    def register(
        self,
        data: RegisterRequest,
    ) -> User:


        if self.repository.exists_by_email(
            data.email,
        ):

            raise ConflictException(
                "Bu e-posta adresi zaten kayıtlı.",
            )


        user = User(
            first_name=data.first_name,
            last_name=data.last_name,
            email=data.email,
            password_hash=hash_password(
                data.password,
            ),
            profile_image=data.profile_image,
            status=UserStatus.ACTIVE,
        )


        with self.uow:

            self.repository.create(
                user,
            )

            self.uow.flush()

            self.uow.refresh(
                user,
            )


        return user



    # --------------------------------------------------
    # LOGIN
    # --------------------------------------------------

    def login(
        self,
        data: LoginRequest,
    ) -> TokenResponse:


        user = self.repository.get_by_email(
            data.email,
        )


        if user is None:

            self._audit_login(False, data.email, reason="unknown_user")
            raise BadRequestException(
                "E-posta veya şifre hatalı.",
            )


        if not verify_password(
            data.password,
            user.password_hash,
        ):

            self._audit_login(False, data.email, user.id, reason="bad_password")
            raise BadRequestException(
                "E-posta veya şifre hatalı.",
            )


        if user.status != UserStatus.ACTIVE:

            self._audit_login(False, data.email, user.id, reason="inactive")
            raise ForbiddenException(
                "Hesabınız aktif değil.",
            )


        self._audit_login(True, data.email, user.id)

        return TokenResponse(

            access_token=create_access_token(
                subject=str(user.id),
            ),

            refresh_token=create_refresh_token(
                subject=str(user.id),
            ),
        )



    # --------------------------------------------------
    # REFRESH TOKEN
    # --------------------------------------------------

    def refresh_token(
        self,
        data: RefreshTokenRequest,
    ) -> TokenResponse:


        payload = verify_refresh_token(
            data.refresh_token,
        )


        user_id = payload.get(
            "sub",
        )


        if user_id is None:

            raise BadRequestException(
                "Oturum yenilenemedi, lütfen tekrar giriş yapın.",
            )


        try:

            user_uuid = UUID(
                user_id,
            )

        except ValueError:

            raise BadRequestException(
                "Geçersiz oturum bilgisi.",
            )


        user = self.repository.get(
            user_uuid,
        )


        if user is None:

            raise NotFoundException(
                "Kullanıcı bulunamadı.",
            )


        if user.status != UserStatus.ACTIVE:

            raise ForbiddenException(
                "Hesabınız aktif değil.",
            )


        return TokenResponse(

            access_token=create_access_token(
                subject=str(user.id),
            ),

            refresh_token=create_refresh_token(
                subject=str(user.id),
            ),
        )



    # --------------------------------------------------
    # CURRENT USER
    # --------------------------------------------------

    def me( 
        self,
        user: User,
    ) -> MeResponse:

        return MeResponse.model_validate(
            user,
        )



    # --------------------------------------------------
    # LOGOUT
    # --------------------------------------------------

    def logout(
        self,
    ) -> dict:

        return {
            "message": "Successfully logged out."
        }



    # --------------------------------------------------
    # UPDATE PROFILE
    # --------------------------------------------------

    def update_profile(
        self,
        user: User,
        data: UpdateProfilePayload,
    ) -> User:

        user.first_name = data.first_name
        user.last_name = data.last_name

        with self.uow:
            self.uow.flush()
            self.uow.refresh(user)

        return user



    # --------------------------------------------------
    # CHANGE PASSWORD
    # --------------------------------------------------

    def change_password(
        self,
        user: User,
        data: ChangePasswordPayload,
    ) -> dict:

        if user.has_password and not verify_password(data.current_password or "", user.password_hash):
            raise BadRequestException("Mevcut şifre hatalı.")

        user.password_hash = hash_password(data.new_password)

        with self.uow:
            self.uow.flush()
        
        return {"message": "Şifre başarıyla güncellendi."}



    # --------------------------------------------------
    # GOOGLE SIGN-IN
    # --------------------------------------------------

    def login_with_google(
        self,
        profile: "GoogleProfile",
    ) -> TokenResponse:
        """
        Signs in with a verified Google profile.

        - Existing account with the same e-mail (any case): signed in (linked).
        - No account: a new ACTIVE user without a password is created; the
          frontend then continues to business creation like a normal sign-up.
        - Inactive or deleted accounts are refused.
        """
        from app.modules.auth.google import GOOGLE_PASSWORD_MARKER, GoogleAuthError

        if not profile.email_verified:
            self._audit_login(False, profile.email, method="google", reason="email_not_verified")
            raise GoogleAuthError("email_not_verified")

        user = self.repository.get_by_email_any_case(profile.email)

        if user is not None:
            if user.is_deleted or user.status != UserStatus.ACTIVE:
                self._audit_login(False, profile.email, user.id, method="google", reason="inactive")
                raise GoogleAuthError("account_inactive")
            if not user.profile_image and profile.picture:
                user.profile_image = profile.picture[:500]
                with self.uow:
                    self.uow.flush()
        else:
            local_part = profile.email.split("@")[0]
            user = User(
                first_name=(profile.given_name or profile.name or local_part)[:100],
                last_name=(profile.family_name or "")[:100],
                email=profile.email.strip().lower(),
                password_hash=GOOGLE_PASSWORD_MARKER,
                profile_image=(profile.picture or None) and profile.picture[:500],
                status=UserStatus.ACTIVE,
            )
            with self.uow:
                self.repository.create(user)
                self.uow.flush()
                self.uow.refresh(user)

        self._audit_login(True, profile.email, user.id, method="google")

        return TokenResponse(
            access_token=create_access_token(subject=str(user.id)),
            refresh_token=create_refresh_token(subject=str(user.id)),
        )
