"""AUTO-GENERATED from system/ivxapi/component.art, DO NOT EDIT (regen via gen-manifest).

A base :class:`DeploymentLayer` on the orthogonal-ARA engine
(:mod:`artheia.manifest.deployment`). Each cluster member maps to one
EXECUTION-axis process; provided interfaces map to SERVICE-axis instances.

``machine`` is intentionally LEFT OPEN on every process: this is a BASE
manifest — a deploy variant binds each process to a machine (see
a rig variant like ``manifest/<name>/rig.py`` for the override idiom).
``validate()`` of THIS
base therefore reports ``machine`` Undefined; that is expected — the variant
makes it consistent.

Authoring style: inline + literal. The process / service rows ARE the table.
"""
from __future__ import annotations

from artheia.manifest.algebra import Default, Explicit
from artheia.manifest.deployment import (
    ApplicationLayer,
    ApplicationSetLayer,
    DeploymentLayer,
    ExecutionLayer,
    ProcessLayer,
    ServiceInstanceLayer,
    ServiceLayer,
)

DEPLOYMENT = DeploymentLayer(
    execution=ExecutionLayer(processes={
        ProcessLayer(
            name='console', executable=Explicit('//apps/Console/main:ivxapi'),
            start_cmd=Explicit('bin/console'), function_group=Explicit('applications'),
            fg_states={"Startup", "Running"},
        ),
        ProcessLayer(
            name='tuner', executable=Explicit('//apps/Tuner/main:ivxapi'),
            start_cmd=Explicit('bin/tuner'), function_group=Explicit('applications'),
            fg_states={"Startup", "Running"},
        ),
    }),
    service=ServiceLayer(instances={
        ServiceInstanceLayer(
            name='console_physical', interface=Explicit('system.ivxapi.Physical'),
            instance_id=Explicit(1),
            provided_by=Explicit('console'),
        ),
        ServiceInstanceLayer(
            name='console_decisions', interface=Explicit('system.ivxapi.Decisions'),
            instance_id=Explicit(2),
            provided_by=Explicit('console'),
        ),
        ServiceInstanceLayer(
            name='console_grants', interface=Explicit('system.ivxapi.Grants'),
            instance_id=Explicit(3),
            provided_by=Explicit('console'),
        ),
        ServiceInstanceLayer(
            name='console_feedback', interface=Explicit('system.ivxapi.Feedback'),
            instance_id=Explicit(4),
            provided_by=Explicit('console'),
        ),
        ServiceInstanceLayer(
            name='console_applied', interface=Explicit('system.ivxapi.Applied'),
            instance_id=Explicit(5),
            provided_by=Explicit('console'),
        ),
        ServiceInstanceLayer(
            name='console_tuning', interface=Explicit('system.ivxapi.Tuning'),
            instance_id=Explicit(6),
            provided_by=Explicit('console'),
        ),
        ServiceInstanceLayer(
            name='console_zooming', interface=Explicit('system.ivxapi.Zooming'),
            instance_id=Explicit(7),
            provided_by=Explicit('console'),
        ),
        ServiceInstanceLayer(
            name='tuner_catalog', interface=Explicit('system.ivxapi.Catalog'),
            instance_id=Explicit(8),
            provided_by=Explicit('tuner'),
        ),
        ServiceInstanceLayer(
            name='tuner_snapshot', interface=Explicit('system.ivxapi.Snapshot'),
            instance_id=Explicit(9),
            provided_by=Explicit('tuner'),
        ),
        ServiceInstanceLayer(
            name='tuner_outcomequery', interface=Explicit('system.ivxapi.OutcomeQuery'),
            instance_id=Explicit(10),
            provided_by=Explicit('tuner'),
        ),
        ServiceInstanceLayer(
            name='tuner_changes', interface=Explicit('system.ivxapi.Changes'),
            instance_id=Explicit(11),
            provided_by=Explicit('tuner'),
        ),
        ServiceInstanceLayer(
            name='tuner_loss', interface=Explicit('system.ivxapi.Loss'),
            instance_id=Explicit(12),
            provided_by=Explicit('tuner'),
        ),
        ServiceInstanceLayer(
            name='tuner_outcomes', interface=Explicit('system.ivxapi.Outcomes'),
            instance_id=Explicit(13),
            provided_by=Explicit('tuner'),
        ),
    }),
    applications=ApplicationSetLayer(applications={
        # one AA bundling every process; host bound by the variant.
        ApplicationLayer(name='ivxapi', processes={'console', 'tuner'}),
    }),
)


# Per-process supervisor metadata (modules + nodes) resolved from
# the .art at gen-manifest time. serialize-manifest folds this into the
# executor.json worker leaves. DeploymentLayer stays transport-free.
PROCESS_NODES = {   'console': {   'modules': ['apps/Console'],
                   'nodes': [   {   'name': 'host',
                                    'reporting': True,
                                    'tipc_instance': '0',
                                    'tipc_type': '0xd0495701'},
                                {   'name': 'policy',
                                    'reporting': True,
                                    'tipc_instance': '0',
                                    'tipc_type': '0xd0495702'},
                                {   'name': 'shell',
                                    'reporting': True,
                                    'tipc_instance': '0',
                                    'tipc_type': '0xd0495703'},
                                {   'name': 'camera',
                                    'reporting': True,
                                    'tipc_instance': '0',
                                    'tipc_type': '0xd0495705'}]},
    'tuner': {   'modules': ['apps/Tuner'],
                 'nodes': [   {   'name': 'radio',
                                  'reporting': True,
                                  'tipc_instance': '0',
                                  'tipc_type': '0xd0495704'}]}}


# Per-process static params defaults derived from the .art at
# gen-manifest time. serialize-manifest emits config/<fc>.json per
# machine from this — no .art backtrack needed at install/deploy time.
PROCESS_PARAMS = {   'console': {   'aliases': {   'camera': 'map_camera',
                                  'host': 'peripheral_host',
                                  'policy': 'experience'},
                   'nodes': {},
                   'package': 'system.ivxapi'},
    'tuner': {'nodes': {}, 'package': 'system.ivxapi'}}


# Per-process etcd config-defaults derived from the .art at
# gen-manifest time. serialize-manifest emits config-defaults.json per
# machine for the first-boot etcd seed (migration/seed.py).
PROCESS_CONFIG_DEFAULTS = {   'console': {'configs': {}, 'package': 'system.ivxapi'},
    'tuner': {'configs': {}, 'package': 'system.ivxapi'}}
