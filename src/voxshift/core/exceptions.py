"""Hiérarchie d'exceptions de VoxShift.

Chaque exception porte un message destiné à l'utilisateur (en français) et,
facultativement, une piste de résolution affichée dans l'interface.
"""

from __future__ import annotations


class VoxShiftError(Exception):
    """Erreur de base."""

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.message = message
        self.hint = hint

    def user_message(self) -> str:
        return f"{self.message}\n→ {self.hint}" if self.hint else self.message


class ConfigurationError(VoxShiftError):
    pass


class AudioBackendError(VoxShiftError):
    """Le serveur audio (PipeWire/PulseAudio) est injoignable ou a refusé une opération."""


class DeviceNotFoundError(AudioBackendError):
    pass


class DeviceDisconnectedError(AudioBackendError):
    pass


class VirtualMicrophoneError(AudioBackendError):
    pass


class EngineError(VoxShiftError):
    pass


class EngineUnavailableError(EngineError):
    """Le moteur demandé ne peut pas fonctionner sur cette machine (dépendance, modèle, matériel)."""


class ModelError(EngineError):
    pass


class ModelNotFoundError(ModelError):
    pass


class ModelIntegrityError(ModelError):
    """Empreinte SHA-256 différente de celle attendue."""


class ModelSecurityError(ModelError):
    """Le fichier modèle contient du code ou des objets non autorisés."""


class ConsentRequiredError(VoxShiftError):
    """Une voix d'une personne réelle ne peut être utilisée sans consentement documenté."""


class RemoteEngineError(EngineError):
    pass


class PrivacyError(VoxShiftError):
    """Opération refusée par la politique de confidentialité (ex. envoi audio distant non autorisé)."""
