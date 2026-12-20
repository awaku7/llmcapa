from __future__ import annotations

import importlib
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def _dispatcher():
    sys.path.insert(0, str(SCRIPTS))
    try:
        return importlib.import_module("_update_all_providers")
    finally:
        sys.path.remove(str(SCRIPTS))


def test_each_bundled_catalog_is_dispatchable_or_explicitly_unavailable():
    dispatcher = _dispatcher()
    catalog_names = {
        path.stem
        for path in (ROOT / "src" / "llmcapa" / "data").glob("*.json")
        if path.name != "__init__.py"
    }
    normalized_names = {
        dispatcher.CATALOG_NAME_ALIASES.get(name, name) for name in catalog_names
    }

    assert normalized_names == (
        set(dispatcher.PROVIDER_SCRIPTS) | set(dispatcher.UNSUPPORTED_CATALOGS)
    )
    assert not (set(dispatcher.PROVIDER_SCRIPTS) & set(dispatcher.UNSUPPORTED_CATALOGS))


def test_all_dispatch_targets_exist_and_are_provider_specific():
    dispatcher = _dispatcher()

    for provider, relative_script in dispatcher.PROVIDER_SCRIPTS.items():
        script = SCRIPTS / relative_script
        assert script.is_file(), (provider, relative_script)
        assert "openrouter_providers" not in script.parts

    for provider, args in dispatcher.PROVIDER_ARGS.items():
        if provider == "huggingface":
            assert dispatcher.PROVIDER_SCRIPTS[provider] == "_scrape_huggingface.py"
            assert args == ["--save"]
        elif provider in {"llama-cpp", "lmstudio", "vllm"}:
            assert (
                dispatcher.PROVIDER_SCRIPTS[provider]
                == "_update_local_inference_catalogs_from_hf.py"
            )
            assert args == ["--provider", provider]
        else:
            assert (
                dispatcher.PROVIDER_SCRIPTS[provider] == "_update_hf_official_orgs.py"
            )
            assert args == ["--provider", provider]


def test_catalog_filename_aliases_resolve_to_dispatch_keys():
    dispatcher = _dispatcher()
    assert dispatcher.CATALOG_NAME_ALIASES == {
        "azure_foundry": "azure-foundry",
        "foundry_local": "foundry-local",
        "llama_cpp": "llama-cpp",
    }
    assert dispatcher.PROVIDER_SCRIPTS["azure-foundry"] == "_update_azure_foundry.py"
    assert dispatcher.PROVIDER_SCRIPTS["foundry-local"] == "_update_foundry_local.py"
    for name in ("llama-cpp", "lmstudio", "vllm"):
        assert (
            dispatcher.PROVIDER_SCRIPTS[name]
            == "_update_local_inference_catalogs_from_hf.py"
        )
        assert dispatcher.PROVIDER_ARGS[name] == ["--provider", name]


def test_vllm_refresh_uses_the_bundled_huggingface_snapshot():
    dispatcher = _dispatcher()
    assert "vllm" not in dispatcher.UNSUPPORTED_CATALOGS
    assert (
        dispatcher.PROVIDER_SCRIPTS["vllm"]
        == "_update_local_inference_catalogs_from_hf.py"
    )
    assert all(
        "openrouter_providers" not in path
        for path in dispatcher.PROVIDER_SCRIPTS.values()
    )
    assert dispatcher.PROVIDER_SCRIPTS["openrouter"] == "_update_openrouter.py"


def test_newly_supported_catalogs_have_individual_update_scripts():
    dispatcher = _dispatcher()
    expected = {
        "fal": "_update_fal.py",
        "laya": "_update_laya.py",
        "liquid": "_update_liquid.py",
        "modellix": "_update_modellix.py",
        "modellix_media": "_update_modellix_media.py",
        "perplexity-router": "_update_perplexity_router.py",
        "typesafe": "_update_typesafe.py",
    }
    for provider, script in expected.items():
        assert dispatcher.PROVIDER_SCRIPTS[provider] == script


def test_hf_org_updater_can_be_invoked_for_a_single_provider():
    import ast

    source = (SCRIPTS / "_update_hf_official_orgs.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    arguments = {node.arg for node in ast.walk(tree) if isinstance(node, ast.arg)}
    assert "provider" in arguments or '"--provider"' in source
    assert (
        "selected = {args.provider: ORGS[args.provider]} if args.provider else ORGS"
        in source
    )


def test_dispatcher_does_not_schedule_global_postprocessors():
    source = (SCRIPTS / "_update_all_providers.py").read_text(encoding="utf-8")
    assert "_run_capability_postprocessors" not in source
    assert "_image_capability_postprocess.py" not in source
    assert "_preserve_capabilities" not in source
    assert "_read_catalogs" not in source
    assert "_write_catalog" not in source
    assert ".write_text(" not in source
    assert ".write_bytes(" not in source


def test_provider_updaters_do_not_reference_removed_history_file():
    references = []
    for script in SCRIPTS.rglob("*.py"):
        source = script.read_text(encoding="utf-8")
        if "provider_update_log.md" in source:
            references.append(script.relative_to(SCRIPTS).as_posix())
    assert not references, f"removed update log is still referenced: {references}"


def test_all_29_previously_metadata_only_catalogs_have_inventory_updaters():
    dispatcher = _dispatcher()
    hf_updater = importlib.util.spec_from_file_location(
        "test_hf_inventory_updater", SCRIPTS / "_update_hf_official_orgs.py"
    )
    assert hf_updater and hf_updater.loader
    hf_module = importlib.util.module_from_spec(hf_updater)
    hf_updater.loader.exec_module(hf_module)
    hf_publishers = set(hf_module.ORGS)
    provider_level = {
        "ai21": "provider_updates/ai21.py",
        "bytedance-seed": "provider_updates/bytedance-seed.py",
        "huggingface": "_scrape_huggingface.py",
        "morph": "provider_updates/morph.py",
        "perplexity": "provider_updates/perplexity.py",
        "poolside": "provider_updates/poolside.py",
        "relace": "provider_updates/relace.py",
        "sakana": "provider_updates/sakana.py",
        "thinkingmachines": "provider_updates/thinkingmachines.py",
        "writer": "provider_updates/writer.py",
        "z-ai": "provider_updates/z-ai.py",
    }
    static_hf_local = {"llama-cpp", "lmstudio"}
    assert len(hf_publishers) == 16
    assert len(provider_level) == 11
    assert len(hf_publishers) + len(provider_level) + len(static_hf_local) == 29
    assert all(
        dispatcher.PROVIDER_SCRIPTS[name] == "_update_hf_official_orgs.py"
        for name in hf_publishers
    )
    assert all(
        dispatcher.PROVIDER_SCRIPTS[name] == script
        for name, script in provider_level.items()
    )
    assert all(
        dispatcher.PROVIDER_SCRIPTS[name]
        == "_update_local_inference_catalogs_from_hf.py"
        for name in static_hf_local
    )


@pytest.mark.parametrize(
    ("codes", "expected", "calls"),
    [
        ([0], 0, ["check"]),
        ([1, 0, 0], 0, ["check", "build", "check"]),
        ([1, 2], 2, ["check", "build"]),
        ([1, 0, 3], 3, ["check", "build", "check"]),
    ],
)
def test_sync_catalog_db(monkeypatch, tmp_path, codes, expected, calls):
    dispatcher = _dispatcher()
    observed = []
    results = iter(codes)

    def run(command, **kwargs):
        assert kwargs["cwd"] == tmp_path
        assert command[:2] == [
            sys.executable,
            str(tmp_path / "scripts" / "build_catalog_db.py"),
        ]
        observed.append("check" if "--check" in command else "build")
        return subprocess.CompletedProcess(command, next(results))

    monkeypatch.setattr(dispatcher.subprocess, "run", run)
    assert dispatcher.sync_catalog_db(tmp_path) == expected
    assert observed == calls


@pytest.mark.parametrize(
    ("actions", "skip", "updater_code", "sync_expected"),
    [
        (False, False, 0, True),
        (True, False, 0, False),
        (False, True, 0, False),
        (False, False, 7, False),
    ],
)
def test_dispatcher_syncs_only_after_successful_local_update(
    monkeypatch, actions, skip, updater_code, sync_expected
):
    dispatcher = _dispatcher()
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    if actions:
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
    argv = ["update", "--provider", "openai"]
    if skip:
        argv.append("--skip-sqlite")
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(
        dispatcher.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, updater_code),
    )
    synced = []

    def sync(root):
        synced.append(root)
        return 0

    monkeypatch.setattr(dispatcher, "sync_catalog_db", sync)
    assert dispatcher.main() == updater_code
    assert bool(synced) == sync_expected
