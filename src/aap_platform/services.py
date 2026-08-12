from __future__ import annotations

from dataclasses import dataclass

from .a2a_gateway import A2AGateway
from .adapters import AdapterManager, GenericProcessAdapter, WindowsUIAutomationAdapter
from .audit import AuditService
from .config import Settings
from .db import Database
from .forge import AdapterForge
from .grants import GrantService
from .identity import IdentityManager
from .model_pool import ModelPool
from .models import ModelProfile
from .orchestrator import WorkflowOrchestrator
from .plugins import AgentPluginLoader
from .registry import ActionService, AppRegistry, ProcessDiscovery
from .runtime import LogicalAgentRuntime


@dataclass(slots=True)
class Services:
    settings: Settings
    db: Database
    identity: IdentityManager
    audit: AuditService
    adapters: AdapterManager
    discovery: ProcessDiscovery
    registry: AppRegistry
    grants: GrantService
    actions: ActionService
    forge: AdapterForge
    plugins: AgentPluginLoader
    models: ModelPool
    runtime: LogicalAgentRuntime
    orchestrator: WorkflowOrchestrator
    a2a: A2AGateway


def build_services(settings: Settings) -> Services:
    settings.ensure_directories()
    db = Database(settings.database_path)
    identity = IdentityManager(settings.identity_dir)
    audit = AuditService(db, identity)
    adapters = AdapterManager()
    adapters.register(GenericProcessAdapter())
    adapters.register(WindowsUIAutomationAdapter())
    discovery = ProcessDiscovery()
    registry = AppRegistry(db, adapters, discovery, audit)
    grants = GrantService(db, identity, audit)
    actions = ActionService(registry, adapters, grants, audit)
    forge = AdapterForge()
    models = ModelPool(db)
    models.ensure_default(
        ModelProfile(
            id="model_default",
            name="Default Model",
            provider=(
                "openai_compatible"
                if settings.model_provider == "openai_compatible"
                else "echo"
            ),
            base_url=settings.model_base_url,
            model=settings.model_name,
            api_key_env=settings.model_api_key_env,
            concurrency=1,
        )
    )
    runtime = LogicalAgentRuntime(db, registry, models)
    orchestrator = WorkflowOrchestrator(db, registry, runtime, actions, audit)
    plugins = AgentPluginLoader(settings.plugin_dir, db, adapters, audit)
    a2a = A2AGateway(settings, registry, runtime)
    return Services(
        settings=settings,
        db=db,
        identity=identity,
        audit=audit,
        adapters=adapters,
        discovery=discovery,
        registry=registry,
        grants=grants,
        actions=actions,
        forge=forge,
        plugins=plugins,
        models=models,
        runtime=runtime,
        orchestrator=orchestrator,
        a2a=a2a,
    )
