from .base import ActionResult, Adapter, AdapterContext, AdapterError, AdapterManager
from .generic import GenericProcessAdapter, ManifestAdapter, WindowsUIAutomationAdapter

__all__ = [
    "ActionResult",
    "Adapter",
    "AdapterContext",
    "AdapterError",
    "AdapterManager",
    "GenericProcessAdapter",
    "ManifestAdapter",
    "WindowsUIAutomationAdapter",
]
