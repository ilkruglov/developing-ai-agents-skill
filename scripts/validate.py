#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_source_lock import TRANSLATION_COMMIT, TRANSLATION_DIRECTORY, UPSTREAM_COMMIT
from source_anchors import (
    LOCAL_SOURCE_ANCHOR,
    LOCK_RELATIVE_PATH,
    anchor_key,
    anchor_kind,
    heading_levels,
    iter_skill_documents,
    normalize,
    section_text,
)

PLUGIN_NAME = "developing-ai-agents"
MARKETPLACE_NAME = "developing-ai-agents-skill"
PLUGIN_DIRECTORY = Path("plugins") / PLUGIN_NAME
PLUGIN_SOURCE = f"./{PLUGIN_DIRECTORY.as_posix()}"
SKILL_DIRECTORY = PLUGIN_DIRECTORY / "skills" / PLUGIN_NAME
# Набор сценариев, по которому считается покрытие плейбуков и шаблонов. Прежние
# наборы (evals/benchmark-v2.json, benchmark-v3.json) и замеры benchmarks/v2–v6
# остаются в репозитории как история: покрытие они не подтверждают, и
# обязательными не считаются.
ACTIVE_BENCHMARK = PLUGIN_DIRECTORY / "evals" / "benchmark-v4.json"
# Предел спецификации Agent Skills (agentskills.io/specification). Claude Code
# режет описание в списке скиллов только после 1536 символов, но плагин уходит
# и в Codex, и в другие клиенты спецификации.
MAX_DESCRIPTION_LENGTH = 1024
DESCRIPTION_KEY = "description:"
# С этих символов простой скаляр YAML начинаться не может: кавычки, блоки,
# якоря и ссылки, теги, директивы, списки, отображения, комментарии.
DESCRIPTION_BAD_START = "'\"|>&*!%@`[{#?-"
DESCRIPTION_HINT = "пиши description одной простой строкой"

REQUIRED_PATHS = (
    ".agents/plugins/marketplace.json",
    ".claude-plugin/marketplace.json",
    str(PLUGIN_DIRECTORY / ".codex-plugin" / "plugin.json"),
    str(PLUGIN_DIRECTORY / ".claude-plugin" / "plugin.json"),
    str(PLUGIN_DIRECTORY / "LICENSE"),
    str(PLUGIN_DIRECTORY / "NOTICE"),
    str(PLUGIN_DIRECTORY / "SOURCE.json"),
    str(ACTIVE_BENCHMARK),
    str(SKILL_DIRECTORY / "SKILL.md"),
    # Справочники, на которые ведёт маршрут SKILL.md. Плейбуки, шаблоны и
    # конспекты здесь не перечислены: их проверяют маршрутизация и покрытие.
    str(SKILL_DIRECTORY / "references" / "glossary.md"),
    str(SKILL_DIRECTORY / "references" / "symptoms.md"),
    str(SKILL_DIRECTORY / "references" / "source-map.md"),
    "README.md",
    "LICENSE",
    "NOTICE",
    "SOURCE.json",
    str(SKILL_DIRECTORY / "agents" / "openai.yaml"),
    str(SKILL_DIRECTORY / "references" / "source-book" / "introduction.md"),
    str(SKILL_DIRECTORY / "references" / "source-book" / "chapter1.md"),
    str(SKILL_DIRECTORY / "references" / "source-book" / "chapter2.md"),
    str(SKILL_DIRECTORY / "references" / "source-book" / "chapter3.md"),
    str(SKILL_DIRECTORY / "references" / "source-book" / "chapter4.md"),
    str(SKILL_DIRECTORY / "references" / "source-book" / "chapter5.md"),
    str(SKILL_DIRECTORY / "references" / "source-book" / "chapter6.md"),
    str(SKILL_DIRECTORY / "references" / "source-book" / "chapter7.md"),
    str(SKILL_DIRECTORY / "references" / "source-book" / "chapter8.md"),
    str(SKILL_DIRECTORY / "references" / "source-book" / "chapter9.md"),
    str(SKILL_DIRECTORY / "references" / "source-book" / "chapter10.md"),
    str(SKILL_DIRECTORY / "references" / "source-book" / "afterword.md"),
    str(SKILL_DIRECTORY / "references" / "source-book" / "reference-answers.md"),
)
AUTHOR_ATTRIBUTION = (
    "Bojie Li",
    "https://github.com/bojieli",
    "https://github.com/bojieli/ai-agent-book",
    "https://github.com/ilkruglov/ai-agent-book",
)
# NOTICE и SOURCE.json называют те же коммиты и каталог перевода, по которым
# собраны вложенная книга и lock-файл якорей: при смене издания устаревшие
# метаданные иначе остались бы в пакете незамеченными.
SOURCE_ATTRIBUTION = AUTHOR_ATTRIBUTION + (
    UPSTREAM_COMMIT,
    TRANSLATION_COMMIT,
    TRANSLATION_DIRECTORY,
)
# README называет издание короткими коммитами и каталогом перевода.
README_ATTRIBUTION = AUTHOR_ATTRIBUTION + (
    UPSTREAM_COMMIT[:8],
    TRANSLATION_COMMIT[:8],
    TRANSLATION_DIRECTORY,
)
REQUIRED_ATTRIBUTIONS = {
    "README.md": README_ATTRIBUTION,
    "NOTICE": SOURCE_ATTRIBUTION,
    "SOURCE.json": SOURCE_ATTRIBUTION,
    str(PLUGIN_DIRECTORY / "NOTICE"): SOURCE_ATTRIBUTION,
    str(PLUGIN_DIRECTORY / "SOURCE.json"): SOURCE_ATTRIBUTION,
}
NON_LOCAL_SOURCE_PATH = re.compile(r"(?<![-\w/])book/")
MARKDOWN_LINK = re.compile(r"(?<!!)\[[^\]]*\]\((?P<target>[^)]+)\)")
# Цитата закрывается последней кавычкой перед ссылкой, а не первой встреченной:
# книга часто цитирует сама себя, и вложенные «...» иначе обрывали бы совпадение,
# из-за чего такая строка молча переставала считаться цитатой и не проверялась.
CHAPTER_QUOTE = re.compile(
    r"^>\s*«(?P<quote>.{3,200})»\s*[—-]\s*`"
    r"(?P<path>references/source-book/[A-Za-z0-9._/-]+\.md):(?P<start>\d+)`",
    re.MULTILINE,
)
CHAPTER_QUOTE_MARKER = re.compile(r"^>\s*«", re.MULTILINE)
# Адресные якоря без allowlist: заголовок раздела и строка редакционной пометки
# русского издания. Обычный абзац требует явного обоснования в allowed_inline.
ANCHOR_KINDS = frozenset({"heading", "note"})
CHAPTERS_DIRECTORY = SKILL_DIRECTORY / "references" / "chapters"
# Строка «Раздел» записи конспекта; сверяется только первая ссылка, остальные
# в той же строке перечисляют подразделы.
SECTION_LINE = re.compile(
    r"^Раздел: `(?P<path>references/source-book/[A-Za-z0-9._/-]+\.md):"
    r"(?P<start>\d+)(?:-\d+)?`"
)
# Похоже на строку «Раздел», но в другом формате: «**Раздел:**», «- Раздел:»,
# без обратных кавычек. Такая строка иначе молча выпала бы из сверки.
SECTION_MARKER = re.compile(r"^[\s>*_\-]*Разделы?[*_\s]*[:—–-]")
SECTION_LINE_FORMAT = "Раздел: `references/source-book/<file>.md:N`"
# Строка «Источник» в шапке конспекта называет файл книги, который он
# пересказывает; «Вступление главы» ссылается на заголовок этого файла.
SOURCE_LINE = re.compile(
    r"^Источник: `(?P<path>references/source-book/[A-Za-z0-9._/-]+\.md):\d+`"
)
SOURCE_LINE_FORMAT = "Источник: `references/source-book/<file>.md:N`"
# Заголовок записи конспекта, под которым стоит строка «Раздел».
ENTRY_HEADING = re.compile(r"^#{2,3}\s")
# Атрибуты Pandoc в конце заголовка книги: {.unnumbered}, {#id .class}, {-}.
HEADING_ATTRIBUTES = re.compile(r"\s*\{(?:-|[.#][^{}]*)\}\s*$")
# Вступление главы — текст под заголовком главы до первого ##; запись о нём
# ссылается на заголовок главы и с ним по тексту не сверяется.
CHAPTER_INTRO_TITLE = "Вступление главы"
# Служебные записи конспекта: пересказывают главу целиком или ссылаются на
# другие файлы скилла, поэтому строки «Раздел» у них нет.
SERVICE_ENTRY_TITLES = frozenset({"Что решает глава", "Связи"})
SKILL_LINE_LIMIT = 300
REFERENCE_PATH = re.compile(r"references/[A-Za-z0-9._/-]+\.md")
SEMVER = re.compile(
    r"^(0|[1-9]\d*)\."
    r"(0|[1-9]\d*)\."
    r"(0|[1-9]\d*)"
    r"(?:-(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)(?:\."
    r"(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)
PLUGIN_MANIFEST_FIELDS = {
    "id",
    "name",
    "version",
    "description",
    "skills",
    "apps",
    "mcpServers",
    "interface",
    "author",
    "homepage",
    "repository",
    "license",
    "keywords",
}
PLUGIN_INTERFACE_FIELDS = {
    "displayName",
    "shortDescription",
    "longDescription",
    "developerName",
    "category",
    "capabilities",
    "websiteURL",
    "privacyPolicyURL",
    "termsOfServiceURL",
    "brandColor",
    "composerIcon",
    "logo",
    "logoDark",
    "screenshots",
    "defaultPrompt",
    "default_prompt",
}
CLAUDE_MARKETPLACE_SCHEMA = "https://anthropic.com/claude-code/marketplace.schema.json"
CLAUDE_PLUGIN_SCHEMA = "https://json.schemastore.org/claude-code-plugin-manifest.json"
CLAUDE_MARKETPLACE_FIELDS = {
    "$schema",
    "name",
    "description",
    "owner",
    "plugins",
}
CLAUDE_MARKETPLACE_PLUGIN_FIELDS = {
    "name",
    "source",
    "description",
    "version",
    "category",
}
CLAUDE_PLUGIN_MANIFEST_FIELDS = {
    "$schema",
    "name",
    "displayName",
    "version",
    "description",
    "author",
    "homepage",
    "repository",
    "license",
    "keywords",
}
MARKETPLACE_INSTALLATION_POLICIES = {
    "NOT_AVAILABLE",
    "AVAILABLE",
    "INSTALLED_BY_DEFAULT",
}
MARKETPLACE_AUTHENTICATION_POLICIES = {"ON_INSTALL", "ON_USE"}


def parse_link_target(raw_target: str) -> str:
    target = raw_target.strip()
    if target.startswith("<") and ">" in target:
        target = target[1 : target.index(">")]
    else:
        target = target.split(maxsplit=1)[0]
    return unquote(target.split("#", maxsplit=1)[0])


def parse_frontmatter(text: str) -> dict[str, str]:
    lines = text.splitlines()
    if not lines or lines[0] != "---":
        return {}

    values: dict[str, str] = {}
    for line in lines[1:]:
        if line == "---":
            return values
        # Только ключи верхнего уровня: вложенный ключ с тем же именем не
        # должен подменять верхний.
        if ":" not in line or line[:1] in (" ", "\t"):
            continue
        key, value = line.split(":", maxsplit=1)
        values[key.strip()] = value.strip()
    return {}


def description_errors(text: str) -> list[str]:
    """Проверить, что description в SKILL.md — одна простая строка YAML.

    Для такой строки построчное чтение и YAML дают одно и то же значение,
    поэтому её длину можно считать, а саму строку хешировать без парсера
    YAML. Кавычки, блоки, комментарии и продолжения на следующей строке
    меняют значение в YAML и здесь отвергаются, а не угадываются.
    """
    lines = text.splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        return []  # отсутствие frontmatter ловит общая проверка
    block = lines[1 : lines.index("---", 1)]

    def problem(reason: str) -> list[str]:
        return [f"invalid SKILL.md description: {reason}; {DESCRIPTION_HINT}"]

    # Ключ верхнего уровня — строка без отступа; вложенный description под
    # другим ключом верхний не подменяет.
    keys = [
        index
        for index, line in enumerate(block)
        if line[:1] not in (" ", "\t")
        and line.split(":", 1)[0].strip() == "description"
    ]
    if len(keys) != 1:
        return problem(
            f"ожидался один ключ description верхнего уровня, найдено {len(keys)}"
        )
    line = block[keys[0]]
    if not line.startswith(DESCRIPTION_KEY + " ") and line != DESCRIPTION_KEY:
        return problem("строка должна начинаться ровно с «description: »")
    value = line.removeprefix(DESCRIPTION_KEY).strip()
    if not value:
        return problem("пустое значение")
    if value[0] in DESCRIPTION_BAD_START:
        return problem(f"значение начинается с {value[0]!r}")
    if ": " in value or value.endswith(":"):
        return problem("в значении есть «: »")
    if " #" in value:
        return problem("в значении есть « #» — начало комментария")
    following = next((rest for rest in block[keys[0] + 1 :] if rest.strip()), "")
    if following[:1] in (" ", "\t"):
        return problem("значение продолжается на следующей строке с отступом")
    if len(value) > MAX_DESCRIPTION_LENGTH:
        limit = MAX_DESCRIPTION_LENGTH
        return [
            f"SKILL.md description has {len(value)} characters; "
            + f"the Agent Skills specification allows at most {limit}"
        ]
    return []


def is_non_empty_string(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def is_https_url(value: object) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    parsed = urlparse(value)
    return parsed.scheme == "https" and bool(parsed.netloc)


def add_contract_error(errors: list[str], contract: str, detail: str) -> None:
    errors.append(f"invalid {contract}: {detail}")


def iter_markdown_documents(root: Path) -> list[Path]:
    source_root = root / SKILL_DIRECTORY / "references" / "source-book"
    return [
        path
        for path in root.rglob("*.md")
        if source_root not in path.parents
        and ".git" not in path.relative_to(root).parts
        and ".tmp" not in path.relative_to(root).parts
    ]


def iter_source_anchor_documents(root: Path) -> list[Path]:
    documents = iter_markdown_documents(root)
    evals_root = root / PLUGIN_DIRECTORY / "evals"
    if evals_root.is_dir():
        documents.extend(evals_root.rglob("*.json"))
        documents.extend(evals_root.rglob("*.jsonl"))
    return sorted(set(documents))


def validate_marketplace(root: Path, errors: list[str]) -> None:
    marketplace_path = root / ".agents" / "plugins" / "marketplace.json"
    if not marketplace_path.is_file():
        return
    try:
        marketplace = json.loads(marketplace_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(marketplace, dict):
        add_contract_error(errors, "marketplace contract", "root must be an object")
        return
    if marketplace.get("name") != MARKETPLACE_NAME:
        errors.append(f"invalid marketplace name: expected {MARKETPLACE_NAME}")

    unknown_fields = set(marketplace) - {"name", "interface", "plugins"}
    if unknown_fields:
        add_contract_error(
            errors,
            "marketplace contract",
            f"unsupported fields: {', '.join(sorted(unknown_fields))}",
        )

    interface = marketplace.get("interface")
    if interface is not None and not isinstance(interface, dict):
        add_contract_error(
            errors,
            "marketplace contract",
            "interface must be an object",
        )
    elif isinstance(interface, dict):
        interface_fields = set(interface)
        if interface_fields - {"displayName"}:
            add_contract_error(
                errors,
                "marketplace contract",
                "interface contains unsupported fields",
            )
        if "displayName" in interface and not is_non_empty_string(
            interface["displayName"]
        ):
            add_contract_error(
                errors,
                "marketplace contract",
                "interface.displayName must be a non-empty string",
            )

    plugins = marketplace.get("plugins")
    if not isinstance(plugins, list):
        errors.append("invalid marketplace plugin source: plugins must be an array")
        return

    entry = next(
        (
            value
            for value in plugins
            if isinstance(value, dict) and value.get("name") == PLUGIN_NAME
        ),
        None,
    )
    if entry is None:
        add_contract_error(
            errors,
            "marketplace contract",
            f"missing plugin entry {PLUGIN_NAME}",
        )

    source = entry.get("source") if isinstance(entry, dict) else None
    source_path = source.get("path") if isinstance(source, dict) else None
    resolved_source = root / str(source_path).removeprefix("./")
    if source_path != PLUGIN_SOURCE or not resolved_source.is_dir():
        errors.append(
            "invalid marketplace plugin source: expected "
            f"{PLUGIN_NAME} at {PLUGIN_SOURCE}"
        )

    if not isinstance(entry, dict):
        return
    unknown_entry_fields = set(entry) - {"name", "source", "policy", "category"}
    if unknown_entry_fields:
        add_contract_error(
            errors,
            "marketplace contract",
            f"plugin entry contains unsupported fields: "
            f"{', '.join(sorted(unknown_entry_fields))}",
        )

    if not isinstance(source, dict) or source.get("source") != "local":
        add_contract_error(
            errors,
            "marketplace contract",
            "plugin source.source must be local",
        )
    elif set(source) - {"source", "path"}:
        add_contract_error(
            errors,
            "marketplace contract",
            "plugin source contains unsupported fields",
        )

    policy = entry.get("policy")
    if not isinstance(policy, dict):
        add_contract_error(
            errors,
            "marketplace contract",
            "plugin policy must be an object",
        )
    else:
        unknown_policy_fields = set(policy) - {
            "installation",
            "authentication",
            "products",
        }
        if unknown_policy_fields:
            add_contract_error(
                errors,
                "marketplace contract",
                "plugin policy contains unsupported fields",
            )
        if policy.get("installation") not in MARKETPLACE_INSTALLATION_POLICIES:
            add_contract_error(
                errors,
                "marketplace contract",
                "plugin policy.installation is invalid",
            )
        if policy.get("authentication") not in MARKETPLACE_AUTHENTICATION_POLICIES:
            add_contract_error(
                errors,
                "marketplace contract",
                "plugin policy.authentication is invalid",
            )
        products = policy.get("products")
        if products is not None and (
            not isinstance(products, list)
            or not all(is_non_empty_string(product) for product in products)
        ):
            add_contract_error(
                errors,
                "marketplace contract",
                "plugin policy.products must be an array of strings",
            )

    if not is_non_empty_string(entry.get("category")):
        add_contract_error(
            errors,
            "marketplace contract",
            "plugin category must be a non-empty string",
        )


def validate_plugin_manifest(root: Path, errors: list[str]) -> None:
    manifest_path = root / PLUGIN_DIRECTORY / ".codex-plugin" / "plugin.json"
    if not manifest_path.is_file():
        return
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(manifest, dict):
        add_contract_error(errors, "plugin manifest", "root must be an object")
        return

    unknown_fields = set(manifest) - PLUGIN_MANIFEST_FIELDS
    if unknown_fields:
        add_contract_error(
            errors,
            "plugin manifest",
            f"unsupported fields: {', '.join(sorted(unknown_fields))}",
        )

    if manifest.get("name") != PLUGIN_NAME:
        add_contract_error(
            errors,
            "plugin manifest",
            f"name must be {PLUGIN_NAME}",
        )
    version = manifest.get("version")
    if not isinstance(version, str) or SEMVER.fullmatch(version) is None:
        add_contract_error(errors, "plugin manifest", "version must be strict semver")
    if not is_non_empty_string(manifest.get("description")):
        add_contract_error(
            errors,
            "plugin manifest",
            "description must be a non-empty string",
        )
    if manifest.get("skills") != "./skills/":
        add_contract_error(
            errors,
            "plugin manifest",
            "skills path must be ./skills/",
        )

    author = manifest.get("author")
    if not isinstance(author, dict):
        add_contract_error(errors, "plugin manifest", "author must be an object")
    else:
        if set(author) - {"name", "email", "url"}:
            add_contract_error(
                errors,
                "plugin manifest",
                "author contains unsupported fields",
            )
        if not is_non_empty_string(author.get("name")):
            add_contract_error(
                errors,
                "plugin manifest",
                "author.name must be a non-empty string",
            )
        if "email" in author and not is_non_empty_string(author["email"]):
            add_contract_error(
                errors,
                "plugin manifest",
                "author.email must be a non-empty string",
            )
        if "url" in author and not is_https_url(author["url"]):
            add_contract_error(
                errors,
                "plugin manifest",
                "author.url must be an absolute HTTPS URL",
            )

    for field in ("homepage", "repository"):
        if field in manifest and not is_https_url(manifest[field]):
            add_contract_error(
                errors,
                "plugin manifest",
                f"{field} must be an absolute HTTPS URL",
            )
    if "license" in manifest and not is_non_empty_string(manifest["license"]):
        add_contract_error(
            errors,
            "plugin manifest",
            "license must be a non-empty string",
        )
    keywords = manifest.get("keywords")
    if keywords is not None and (
        not isinstance(keywords, list)
        or not all(is_non_empty_string(keyword) for keyword in keywords)
    ):
        add_contract_error(
            errors,
            "plugin manifest",
            "keywords must be an array of strings",
        )

    interface = manifest.get("interface")
    if not isinstance(interface, dict):
        add_contract_error(errors, "plugin manifest", "interface must be an object")
        return
    unknown_interface_fields = set(interface) - PLUGIN_INTERFACE_FIELDS
    if unknown_interface_fields:
        add_contract_error(
            errors,
            "plugin manifest",
            "interface contains unsupported fields: "
            f"{', '.join(sorted(unknown_interface_fields))}",
        )
    for field in (
        "displayName",
        "shortDescription",
        "longDescription",
        "developerName",
        "category",
    ):
        if not is_non_empty_string(interface.get(field)):
            add_contract_error(
                errors,
                "plugin manifest",
                f"interface.{field} must be a non-empty string",
            )
    capabilities = interface.get("capabilities")
    if not isinstance(capabilities, list) or not all(
        is_non_empty_string(capability) for capability in capabilities
    ):
        add_contract_error(
            errors,
            "plugin manifest",
            "interface.capabilities must be an array of strings",
        )
    default_prompt = interface.get(
        "defaultPrompt",
        interface.get("default_prompt"),
    )
    if not is_non_empty_string(default_prompt) and (
        not isinstance(default_prompt, list)
        or not default_prompt
        or not all(is_non_empty_string(prompt) for prompt in default_prompt)
    ):
        add_contract_error(
            errors,
            "plugin manifest",
            "interface.defaultPrompt must be a string or an array of strings",
        )
    for field in ("websiteURL", "privacyPolicyURL", "termsOfServiceURL"):
        if field in interface and not is_https_url(interface[field]):
            add_contract_error(
                errors,
                "plugin manifest",
                f"interface.{field} must be an absolute HTTPS URL",
            )


def validate_claude_marketplace(root: Path, errors: list[str]) -> None:
    marketplace_path = root / ".claude-plugin" / "marketplace.json"
    if not marketplace_path.is_file():
        return
    try:
        marketplace = json.loads(marketplace_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(marketplace, dict):
        add_contract_error(
            errors,
            "Claude marketplace contract",
            "root must be an object",
        )
        return

    unknown_fields = set(marketplace) - CLAUDE_MARKETPLACE_FIELDS
    if unknown_fields:
        add_contract_error(
            errors,
            "Claude marketplace contract",
            f"unsupported fields: {', '.join(sorted(unknown_fields))}",
        )
    if marketplace.get("$schema") != CLAUDE_MARKETPLACE_SCHEMA:
        add_contract_error(
            errors,
            "Claude marketplace contract",
            "unexpected $schema",
        )
    if marketplace.get("name") != MARKETPLACE_NAME:
        add_contract_error(
            errors,
            "Claude marketplace contract",
            f"name must be {MARKETPLACE_NAME}",
        )
    if not is_non_empty_string(marketplace.get("description")):
        add_contract_error(
            errors,
            "Claude marketplace contract",
            "description must be a non-empty string",
        )

    owner = marketplace.get("owner")
    if not isinstance(owner, dict):
        add_contract_error(
            errors,
            "Claude marketplace contract",
            "owner must be an object",
        )
    else:
        if set(owner) - {"name", "email"}:
            add_contract_error(
                errors,
                "Claude marketplace contract",
                "owner contains unsupported fields",
            )
        if not is_non_empty_string(owner.get("name")):
            add_contract_error(
                errors,
                "Claude marketplace contract",
                "owner.name must be a non-empty string",
            )
        if "email" in owner and not is_non_empty_string(owner["email"]):
            add_contract_error(
                errors,
                "Claude marketplace contract",
                "owner.email must be a non-empty string",
            )

    plugins = marketplace.get("plugins")
    if not isinstance(plugins, list):
        add_contract_error(
            errors,
            "Claude marketplace contract",
            "plugins must be an array",
        )
        return
    entry = next(
        (
            value
            for value in plugins
            if isinstance(value, dict) and value.get("name") == PLUGIN_NAME
        ),
        None,
    )
    if not isinstance(entry, dict):
        add_contract_error(
            errors,
            "Claude marketplace contract",
            f"missing plugin entry {PLUGIN_NAME}",
        )
        return

    unknown_entry_fields = set(entry) - CLAUDE_MARKETPLACE_PLUGIN_FIELDS
    if unknown_entry_fields:
        add_contract_error(
            errors,
            "Claude marketplace contract",
            "plugin entry contains unsupported fields: "
            f"{', '.join(sorted(unknown_entry_fields))}",
        )
    source = entry.get("source")
    resolved_source = root / str(source).removeprefix("./")
    if source != PLUGIN_SOURCE or not resolved_source.is_dir():
        errors.append(
            "invalid Claude marketplace source: expected "
            f"{PLUGIN_NAME} at {PLUGIN_SOURCE}"
        )
    if not is_non_empty_string(entry.get("description")):
        add_contract_error(
            errors,
            "Claude marketplace contract",
            "plugin description must be a non-empty string",
        )
    version = entry.get("version")
    if not isinstance(version, str) or SEMVER.fullmatch(version) is None:
        add_contract_error(
            errors,
            "Claude marketplace contract",
            "plugin version must be strict semver",
        )
    if not is_non_empty_string(entry.get("category")):
        add_contract_error(
            errors,
            "Claude marketplace contract",
            "plugin category must be a non-empty string",
        )


def validate_claude_plugin_manifest(root: Path, errors: list[str]) -> None:
    manifest_path = root / PLUGIN_DIRECTORY / ".claude-plugin" / "plugin.json"
    if not manifest_path.is_file():
        return
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(manifest, dict):
        add_contract_error(
            errors,
            "Claude plugin manifest",
            "root must be an object",
        )
        return

    unknown_fields = set(manifest) - CLAUDE_PLUGIN_MANIFEST_FIELDS
    if unknown_fields:
        add_contract_error(
            errors,
            "Claude plugin manifest",
            f"unsupported fields: {', '.join(sorted(unknown_fields))}",
        )
    if manifest.get("$schema") != CLAUDE_PLUGIN_SCHEMA:
        add_contract_error(
            errors,
            "Claude plugin manifest",
            "unexpected $schema",
        )
    if manifest.get("name") != PLUGIN_NAME:
        add_contract_error(
            errors,
            "Claude plugin manifest",
            f"name must be {PLUGIN_NAME}",
        )
    for field in ("displayName", "description", "license"):
        if not is_non_empty_string(manifest.get(field)):
            add_contract_error(
                errors,
                "Claude plugin manifest",
                f"{field} must be a non-empty string",
            )
    version = manifest.get("version")
    if not isinstance(version, str) or SEMVER.fullmatch(version) is None:
        add_contract_error(
            errors,
            "Claude plugin manifest",
            "version must be strict semver",
        )

    author = manifest.get("author")
    if not isinstance(author, dict):
        add_contract_error(
            errors,
            "Claude plugin manifest",
            "author must be an object",
        )
    else:
        if set(author) - {"name", "email", "url"}:
            add_contract_error(
                errors,
                "Claude plugin manifest",
                "author contains unsupported fields",
            )
        if not is_non_empty_string(author.get("name")):
            add_contract_error(
                errors,
                "Claude plugin manifest",
                "author.name must be a non-empty string",
            )
        if "email" in author and not is_non_empty_string(author["email"]):
            add_contract_error(
                errors,
                "Claude plugin manifest",
                "author.email must be a non-empty string",
            )
        if "url" in author and not is_https_url(author["url"]):
            add_contract_error(
                errors,
                "Claude plugin manifest",
                "author.url must be an absolute HTTPS URL",
            )

    for field in ("homepage", "repository"):
        if not is_https_url(manifest.get(field)):
            add_contract_error(
                errors,
                "Claude plugin manifest",
                f"{field} must be an absolute HTTPS URL",
            )
    keywords = manifest.get("keywords")
    if not isinstance(keywords, list) or not all(
        is_non_empty_string(keyword) for keyword in keywords
    ):
        add_contract_error(
            errors,
            "Claude plugin manifest",
            "keywords must be an array of strings",
        )


def validate_plugin_versions(root: Path, errors: list[str]) -> None:
    paths = {
        "Codex": root / PLUGIN_DIRECTORY / ".codex-plugin" / "plugin.json",
        "Claude": root / PLUGIN_DIRECTORY / ".claude-plugin" / "plugin.json",
        "Claude marketplace": root / ".claude-plugin" / "marketplace.json",
    }
    versions: dict[str, str] = {}
    for label, path in paths.items():
        if not path.is_file():
            return
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(payload, dict):
            return
        if label == "Claude marketplace":
            plugins = payload.get("plugins")
            if not isinstance(plugins, list):
                return
            entry = next(
                (
                    value
                    for value in plugins
                    if isinstance(value, dict) and value.get("name") == PLUGIN_NAME
                ),
                None,
            )
            version = entry.get("version") if isinstance(entry, dict) else None
        else:
            version = payload.get("version")
        if not isinstance(version, str):
            return
        versions[label] = version

    if len(set(versions.values())) != 1:
        details = ", ".join(f"{label}={version}" for label, version in versions.items())
        errors.append(f"plugin versions differ: {details}")


def load_lock(root: Path, errors: list[str]) -> dict:
    lock_path = root / LOCK_RELATIVE_PATH
    if not lock_path.is_file():
        errors.append(f"missing required file: {LOCK_RELATIVE_PATH.as_posix()}")
        return {}
    try:
        return json.loads(lock_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        errors.append(f"invalid JSON in {LOCK_RELATIVE_PATH.as_posix()}: {error}")
        return {}


SHA256_HEX = re.compile(r"[0-9a-f]{64}")


def valid_allowlist(
    allowed_inline: object, anchors: dict, errors: list[str]
) -> set[str]:
    """Якоря allowed_inline, чья запись цела и привязана к той же строке книги.

    Запись разрешает абзац, а не номер: её line_sha256 обязан совпадать с хешем
    якоря в lock. Хеш якоря, в свою очередь, сверяется с текущей строкой книги
    проверкой «anchor drift», поэтому после правки книги разрешение не
    переходит молча на другой абзац. Ключ записи не превращается в путь:
    разрешить можно только якорь, на который ссылаются документы. Причина
    обязательна — без неё ревьюер не проверит, зачем ссылка ведёт на абзац.
    Запись с ошибкой — ошибка, и якорь не разрешён.
    """
    if not isinstance(allowed_inline, list):
        errors.append("invalid lock: allowed_inline must be a list")
        return set()
    allowed: set[str] = set()
    for item in allowed_inline:
        key = item.get("anchor") if isinstance(item, dict) else None
        if not isinstance(key, str):
            errors.append(
                f"invalid allowed_inline entry: {item!r}; expected an object "
                "with anchor, reason and line_sha256"
            )
            continue
        reason = item.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            errors.append(f"allowed_inline entry needs a reason: {key}")
            continue
        entry = anchors.get(key)
        digest = item.get("line_sha256")
        if (
            not isinstance(entry, dict)
            or not isinstance(digest, str)
            or not SHA256_HEX.fullmatch(digest)
            or digest != entry.get("line_sha256")
        ):
            errors.append(
                f"allowed_inline entry does not match the book line: {key}; "
                "an allowed paragraph is bound to the line_sha256 of that line, "
                "re-check the anchor and record the hash of the line you allow"
            )
            continue
        allowed.add(key)
    return allowed


def validate_source_lock(root: Path, lock: dict, errors: list[str]) -> None:
    anchors = lock.get("anchors")
    if not isinstance(anchors, dict):
        if lock:
            errors.append("invalid lock: anchors must be an object")
        return

    line_cache: dict[Path, list[str]] = {}
    allowed_keys = valid_allowlist(lock.get("allowed_inline", []), anchors, errors)
    for document in iter_skill_documents(root):
        relative_path = document.relative_to(root)
        text = document.read_text(encoding="utf-8")
        for match in LOCAL_SOURCE_ANCHOR.finditer(text):
            source_path = root / SKILL_DIRECTORY / match.group("path")
            if not source_path.is_file():
                continue
            start = int(match.group("start"))
            key = anchor_key(match.group("path"), start)
            entry = anchors.get(key)
            if entry is None:
                errors.append(
                    f"anchor missing from lock: {key} (referenced in {relative_path})"
                )
                continue
            if source_path not in line_cache:
                line_cache[source_path] = source_path.read_text(
                    encoding="utf-8"
                ).splitlines()
            lines = line_cache[source_path]
            if start > len(lines):
                continue
            # Вид якоря вычисляется по самой строке книги: поле kind в lock-файле
            # можно отредактировать вручную, а текст книги сверяется по хэшу.
            kind = anchor_kind(lines, start)
            if entry.get("kind") != kind:
                errors.append(
                    f"anchor kind mismatch: {key} is {kind}, lock says "
                    f"{entry.get('kind')}; re-run scripts/build_source_lock.py"
                )
            if kind not in ANCHOR_KINDS and key not in allowed_keys:
                errors.append(
                    f"anchor is not a heading: {key} (referenced in {relative_path}); "
                    "point at a section heading or an editorial note, or add it "
                    "to allowed_inline with a reason and the line_sha256 of that line"
                )
            digest = hashlib.sha256(lines[start - 1].encode("utf-8")).hexdigest()
            if digest != entry.get("line_sha256"):
                errors.append(
                    f"anchor drift: {key} no longer matches the locked line; "
                    "re-run scripts/build_source_lock.py and review the diff"
                )


def validate_chapter_quotes(root: Path, errors: list[str]) -> None:
    chapters_root = root / CHAPTERS_DIRECTORY
    if not chapters_root.is_dir():
        return

    line_cache: dict[Path, list[str]] = {}
    for chapter_path in sorted(chapters_root.glob("*.md")):
        relative_path = chapter_path.relative_to(root)
        text = chapter_path.read_text(encoding="utf-8")

        # Нераспознанная цитата опаснее неверной: она не проверяется и при этом
        # выглядит как подтверждённая ссылка на книгу.
        started = len(CHAPTER_QUOTE_MARKER.findall(text))
        parsed = len(CHAPTER_QUOTE.findall(text))
        if started == 0:
            errors.append(
                f"chapter summary without verified quotes: {relative_path}; "
                "a summary that retells the book must cite it"
            )
        if started != parsed:
            errors.append(
                f"unparsed chapter quote in {relative_path}: "
                f"{started} quote lines, {parsed} parsed; "
                "expected format: > «текст» — `references/source-book/chapterN.md:LINE`"
            )

        for match in CHAPTER_QUOTE.finditer(text):
            source_path = root / SKILL_DIRECTORY / match.group("path")
            if not source_path.is_file():
                errors.append(f"source anchor file missing: {match.group('path')}")
                continue
            if source_path not in line_cache:
                line_cache[source_path] = source_path.read_text(
                    encoding="utf-8"
                ).splitlines()
            start = int(match.group("start"))
            haystack = section_text(line_cache[source_path], start)
            needle = normalize(match.group("quote"))
            if needle not in haystack:
                errors.append(
                    "quote not found in anchor section: "
                    f"{relative_path} -> {match.group('path')}:{start}"
                )


def heading_title(line: str) -> str:
    """Текст заголовка без #, атрибутов вида {.unnumbered} и лишних пробелов."""
    return " ".join(HEADING_ATTRIBUTES.sub("", line.lstrip("#")).split())


def read_book(
    root: Path, path: str, line_cache: dict[Path, list[str]]
) -> list[str] | None:
    """Строки файла книги по пути вида references/source-book/X.md."""
    book_path = root / SKILL_DIRECTORY / path
    if not book_path.is_file():
        return None  # о пропавшем файле сообщает проверка якорей
    if book_path not in line_cache:
        line_cache[book_path] = book_path.read_text(encoding="utf-8").splitlines()
    return line_cache[book_path]


def chapter_heading_line(book: list[str]) -> int | None:
    """Заголовок главы — первый заголовок «#» файла книги.

    Строки «#» в блоках кода заголовками не считаются (см. heading_levels).
    """
    return next(
        (number for number, level in heading_levels(book).items() if level == 1),
        None,
    )


def section_title_errors(
    root: Path,
    prefix: str,
    entry_title: str,
    match: re.Match[str],
    line_cache: dict[Path, list[str]],
) -> list[str]:
    """Сверить заголовок записи с заголовком книги по первой ссылке «Раздел».

    Что ссылка ведёт в файл книги из строки «Источник», проверяет вызывающий
    код; «Вступление главы» обязано ссылаться ровно на заголовок этого файла.
    """
    book = read_book(root, match.group("path"), line_cache)
    if book is None:
        return []
    start = int(match.group("start"))
    if start < 1 or start > len(book):
        return []  # о выходе за файл сообщает проверка диапазона
    anchor = f"{match.group('path')}:{start}"
    if start not in heading_levels(book):
        return [f"{prefix} {anchor} is not a heading"]
    if entry_title == CHAPTER_INTRO_TITLE:
        chapter_heading = chapter_heading_line(book)
        if start == chapter_heading:
            return []
        return [
            (
                f'{prefix} entry "{CHAPTER_INTRO_TITLE}" must point at the chapter '
                f"heading {match.group('path')}:{chapter_heading}, "
                f'{anchor} is "{book[start - 1]}"'
            )
        ]
    book_title = heading_title(book[start - 1])
    if entry_title != book_title:
        return [f'{prefix} entry "{entry_title}" points at {anchor} "{book_title}"']
    return []


def validate_section_titles(root: Path, errors: list[str]) -> None:
    """Каждая запись конспекта ссылается строкой «Раздел» на свой раздел книги.

    Хеш в lock-файле ловит сдвиг строк, пока lock не пересобран. После
    обновления книги lock собирается заново, и ссылка «Раздел» может молча
    указывать на соседний раздел. Сверка текста заголовков ловит и этот случай,
    а обязательная строка «Раздел» не даёт записи выпасть из сверки. Строка
    «Источник» в шапке привязывает конспект к его файлу книги.
    """
    chapters_root = root / CHAPTERS_DIRECTORY
    if not chapters_root.is_dir():
        return

    line_cache: dict[Path, list[str]] = {}
    for chapter_path in sorted(chapters_root.glob("*.md")):
        relative_path = chapter_path.relative_to(root)
        lines = chapter_path.read_text(encoding="utf-8").splitlines()
        # Шапка — строки до первой записи; в ней строка «Источник».
        header_end = next(
            (index for index, line in enumerate(lines) if ENTRY_HEADING.match(line)),
            len(lines),
        )
        summary_source = next(
            (
                found.group("path")
                for line in lines[:header_end]
                if (found := SOURCE_LINE.match(line))
            ),
            None,
        )
        if summary_source is None:
            errors.append(
                f"missing source line: {relative_path}: the header before the "
                f"first entry has no line {SOURCE_LINE_FORMAT}"
            )
        # Текущая запись: строка заголовка, его текст и нашлась ли строка «Раздел».
        entries: list[tuple[int, str, bool]] = []
        for number, line in enumerate(lines, start=1):
            if ENTRY_HEADING.match(line):
                entries.append((number, heading_title(line), False))
                continue
            match = SECTION_LINE.match(line)
            if match is None and not SECTION_MARKER.match(line):
                continue
            if entries:
                heading_line, title, _ = entries[-1]
                entries[-1] = (heading_line, title, True)
            if match is None:
                errors.append(
                    f"unparsed section line: {relative_path}:{number}; "
                    f"expected format: {SECTION_LINE_FORMAT}"
                )
                continue
            prefix = f"section title mismatch: {relative_path}:{number}:"
            if not entries:
                errors.append(
                    f"{prefix} no entry heading (## or ###) above the section line"
                )
                continue
            # Конспект пересказывает один файл книги — тот, что в «Источник».
            if summary_source is not None and match.group("path") != summary_source:
                errors.append(
                    "section line points outside the summary's book file: "
                    f"{relative_path}:{number}: "
                    f"{match.group('path')}:{match.group('start')} "
                    f"is not in {summary_source}"
                )
                continue
            errors.extend(
                section_title_errors(root, prefix, entries[-1][1], match, line_cache)
            )

        for number, title, has_section in entries:
            if not has_section and title not in SERVICE_ENTRY_TITLES:
                errors.append(
                    f"missing section line: {relative_path}:{number}: "
                    f'entry "{title}" has no line {SECTION_LINE_FORMAT}'
                )


def validate_benchmark_coverage(root: Path, errors: list[str]) -> None:
    """Каждый playbook и шаблон обязан быть покрыт сценариями бенчмарка.

    Без этой проверки новый playbook добавляется без eval, и его качество
    остаётся непроверенным до первого реального запроса.
    """
    benchmark_path = root / ACTIVE_BENCHMARK
    if not benchmark_path.is_file():
        return  # об отсутствии набора сообщает проверка обязательных файлов
    try:
        payload = json.loads(benchmark_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return  # об ошибке уже сообщила общая проверка JSON

    scenarios = payload.get("evals")
    if not isinstance(scenarios, list):
        errors.append("invalid benchmark: evals must be a list")
        return

    # Минимум считается в разных сценариях: повтор пути в одном сценарии
    # иначе засчитывался бы как второй сценарий.
    covered: dict[str, set[int]] = {}
    names: set[str] = set()
    for index, scenario in enumerate(scenarios):
        name = scenario.get("name", "?")
        # Имя связывает оценки и замеры со сценарием; повтор смешал бы их.
        if isinstance(name, str) and "name" in scenario:
            if name in names:
                errors.append(f"duplicate benchmark scenario name: {name}")
            names.add(name)
        for target in scenario.get("covers", []):
            if index in covered.get(target, set()):
                errors.append(
                    f"benchmark scenario covers a file twice: {target} "
                    f"(scenario {name})"
                )
                continue
            covered.setdefault(target, set()).add(index)
            if not (root / SKILL_DIRECTORY / target).is_file():
                errors.append(
                    f"benchmark covers a missing file: {target} (scenario {name})"
                )

    for group, minimum in (("playbooks", 2), ("templates", 1)):
        group_root = root / SKILL_DIRECTORY / "references" / group
        if not group_root.is_dir():
            continue
        for path in sorted(group_root.glob("*.md")):
            key = f"references/{group}/{path.name}"
            count = len(covered.get(key, set()))
            if count < minimum:
                errors.append(
                    f"insufficient benchmark coverage: {key} "
                    f"covered by {count} scenarios, need {minimum}"
                )


def validate_skill_routing(root: Path, errors: list[str]) -> None:
    skill_path = root / SKILL_DIRECTORY / "SKILL.md"
    if not skill_path.is_file():
        return

    text = skill_path.read_text(encoding="utf-8")
    line_count = len(text.splitlines())
    if line_count > SKILL_LINE_LIMIT:
        errors.append(
            f"SKILL.md exceeds {SKILL_LINE_LIMIT} lines: {line_count}; "
            "move detail into references/"
        )

    listed = {
        match.group(0)
        for match in REFERENCE_PATH.finditer(text)
        if "source-book/" not in match.group(0)
    }
    references_root = root / SKILL_DIRECTORY / "references"
    present = {
        path.relative_to(root / SKILL_DIRECTORY).as_posix()
        for path in references_root.rglob("*.md")
        if "source-book" not in path.parts
    }
    for missing in sorted(present - listed):
        errors.append(f"reference file not listed in SKILL.md: {missing}")
    for dangling in sorted(listed - present):
        errors.append(f"SKILL.md lists missing reference file: {dangling}")


def validate_repository(root: Path) -> list[str]:
    errors: list[str] = []
    line_counts: dict[Path, int] = {}
    for relative_path in REQUIRED_PATHS:
        if not (root / relative_path).is_file():
            errors.append(f"missing required file: {relative_path}")

    for relative_path, required_values in REQUIRED_ATTRIBUTIONS.items():
        path = root / relative_path
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for required_value in required_values:
            if required_value not in text:
                errors.append(
                    f"missing attribution in {relative_path}: {required_value}"
                )

    skill_path = root / SKILL_DIRECTORY / "SKILL.md"
    if skill_path.is_file():
        skill_text = skill_path.read_text(encoding="utf-8")
        frontmatter = parse_frontmatter(skill_text)
        if frontmatter.get("name") != "developing-ai-agents" or not frontmatter.get(
            "description"
        ):
            errors.append(
                "invalid SKILL.md frontmatter: expected name "
                "developing-ai-agents and a non-empty description"
            )
        errors.extend(description_errors(skill_text))

    for json_path in root.rglob("*.json"):
        relative_path = json_path.relative_to(root)
        if ".git" in relative_path.parts or ".tmp" in relative_path.parts:
            continue
        try:
            json.loads(json_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            errors.append(f"invalid JSON in {relative_path}: {error}")

    for jsonl_path in root.rglob("*.jsonl"):
        relative_path = jsonl_path.relative_to(root)
        if ".git" in relative_path.parts or ".tmp" in relative_path.parts:
            continue
        for line_number, line in enumerate(
            jsonl_path.read_text(encoding="utf-8").splitlines(),
            start=1,
        ):
            if not line.strip():
                continue
            try:
                json.loads(line)
            except json.JSONDecodeError as error:
                errors.append(
                    f"invalid JSONL in {relative_path}:{line_number}: {error}"
                )

    validate_marketplace(root, errors)
    validate_plugin_manifest(root, errors)
    validate_claude_marketplace(root, errors)
    validate_claude_plugin_manifest(root, errors)
    validate_plugin_versions(root, errors)

    lock = load_lock(root, errors)
    validate_source_lock(root, lock, errors)
    validate_chapter_quotes(root, errors)
    validate_section_titles(root, errors)
    validate_skill_routing(root, errors)
    validate_benchmark_coverage(root, errors)

    for document_path in iter_source_anchor_documents(root):
        text = document_path.read_text(encoding="utf-8")
        for match in NON_LOCAL_SOURCE_PATH.finditer(text):
            relative_path = document_path.relative_to(root)
            errors.append(
                f"non-local source anchor in {relative_path}: {match.group(0)}"
            )
        for match in LOCAL_SOURCE_ANCHOR.finditer(text):
            source_path = root / SKILL_DIRECTORY / match.group("path")
            start = int(match.group("start"))
            end = int(match.group("end") or start)
            if not source_path.is_file():
                errors.append(f"source anchor file missing: {match.group('path')}")
                continue
            if source_path not in line_counts:
                line_counts[source_path] = len(
                    source_path.read_text(encoding="utf-8").splitlines()
                )
            maximum = line_counts[source_path]
            if start < 1 or end < start or end > maximum:
                relative_path = document_path.relative_to(root)
                errors.append(
                    "source anchor out of range: "
                    f"{match.group(0)} (file has {maximum} lines; "
                    f"referenced in {relative_path})"
                )

    for markdown_path in iter_markdown_documents(root):
        text = markdown_path.read_text(encoding="utf-8")
        for match in MARKDOWN_LINK.finditer(text):
            target = parse_link_target(match.group("target"))
            if not target or target.startswith(("http://", "https://", "mailto:")):
                continue
            resolved_target = (markdown_path.parent / target).resolve()
            if not resolved_target.exists():
                relative_path = markdown_path.relative_to(root)
                errors.append(
                    f"broken Markdown link in {relative_path}: {match.group('target')}"
                )
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate the developing-ai-agents plugin repository"
    )
    parser.add_argument("root", nargs="?", default=".", type=Path)
    args = parser.parse_args()

    root = args.root.resolve()
    errors = validate_repository(root)
    if errors:
        for error in errors:
            print(f"ERROR: {error}")
        return 1

    print(f"Validation passed: {root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
