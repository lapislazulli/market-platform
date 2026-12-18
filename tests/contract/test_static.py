"""The contracts in contracts/ are the reference. This test fails as soon as the code differs from them:
routes, parameters, request fields, limits, status codes, security, and the GraphQL schema. No database needed."""
import json
import os
import subprocess
import sys

import pytest
import yaml
from graphql import build_schema, find_breaking_changes, find_dangerous_changes

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SERVICES = {"auth": "auth.main", "stock": "stock.main", "payment": "payment.main", "dashboard": "dashboard.main", "orders": "app.main",
            "tracking": "tracking.main"}
IGNORED_PATHS = {"/health", "/metrics"}
CONSTRAINTS = ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "minLength", "maxLength", "minItems", "maxItems", "pattern", "enum", "default")
ENV = {"JWT_SECRET": "x" * 32, "DB_HOST": "localhost", "DB_NAME": "market", "DB_USER": "u", "DB_PASSWORD": "p",
       "CATALOG_DB_USER": "u", "CATALOG_DB_PASSWORD": "p", "MONGO_HOST": "localhost"}


def implementation(service):
    """OpenAPI document produced by the code (import only: no server, no database)."""
    cwd = os.path.join(ROOT, "services", "orders") if service == "orders" else os.path.join(ROOT, "services")
    out = subprocess.run([sys.executable, "-c", "import json, %s as m; print(json.dumps(m.app.openapi()))" % SERVICES[service]],
                         cwd=cwd, env={**os.environ, **ENV}, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout.strip().splitlines()[-1])


def contract(service):
    return yaml.safe_load(open(os.path.join(ROOT, "contracts", "openapi", service + ".yaml"), encoding="utf-8"))


def resolve(doc, node):
    if isinstance(node, dict) and "$ref" in node:
        target = doc
        for part in node["$ref"].lstrip("#/").split("/"):
            target = target[part]
        return resolve(doc, target)
    if isinstance(node, dict) and "allOf" in node:
        merged = {"type": "object", "properties": {}, "required": []}
        for part in node["allOf"]:
            p = resolve(doc, part)
            merged["properties"].update(p.get("properties", {}))
            merged["required"] += p.get("required", [])
        return merged
    return node


def types(doc, schema):
    s = resolve(doc, schema)
    if "anyOf" in s:
        return frozenset().union(*(types(doc, x) for x in s["anyOf"]))
    t = s.get("type")
    if t is None:
        return frozenset({"object"} if "properties" in s else {"any"})
    return frozenset(t if isinstance(t, list) else [t])


def constraints(doc, schema):
    s = resolve(doc, schema)
    found = {k: s[k] for k in CONSTRAINTS if k in s}
    for member in s.get("anyOf", []):                      # optional fields: the limits sit inside anyOf in pydantic output
        found.update({k: v for k, v in resolve(doc, member).items() if k in CONSTRAINTS})
    return found


def compare_schema(where, cdoc, c, idoc, i, errors):
    c, i = resolve(cdoc, c), resolve(idoc, i)
    if types(cdoc, c) != types(idoc, i):
        errors.append("%s: type %s in contract, %s in code" % (where, sorted(types(cdoc, c)), sorted(types(idoc, i))))
    if constraints(cdoc, c) != constraints(idoc, i):
        errors.append("%s: limits %s in contract, %s in code" % (where, constraints(cdoc, c), constraints(idoc, i)))
    cp, ip = c.get("properties", {}), i.get("properties", {})
    if cp or ip:
        for name in sorted(set(cp) ^ set(ip)):
            errors.append("%s: field '%s' only in the %s" % (where, name, "contract" if name in cp else "code"))
        if sorted(c.get("required", [])) != sorted(i.get("required", [])):
            errors.append("%s: required %s in contract, %s in code" % (where, sorted(c.get("required", [])), sorted(i.get("required", []))))
        for name in sorted(set(cp) & set(ip)):
            compare_schema("%s.%s" % (where, name), cdoc, cp[name], idoc, ip[name], errors)
    if "items" in c or "items" in i:
        compare_schema(where + "[]", cdoc, c.get("items", {}), idoc, i.get("items", {}), errors)


def operations(doc):
    return {(m.upper(), p): op for p, v in doc["paths"].items() if p not in IGNORED_PATHS for m, op in v.items()}


def compare(service):
    cdoc, idoc = contract(service), implementation(service)
    cops, iops = operations(cdoc), operations(idoc)
    errors = ["%s %s: in the %s only" % (k[0], k[1], "contract" if k in cops else "code") for k in sorted(set(cops) ^ set(iops))]
    for key in sorted(set(cops) & set(iops)):
        c, i, where = cops[key], iops[key], "%s %s" % key
        cpar = {(p["in"], p["name"].lower()): p for p in c.get("parameters", [])}
        ipar = {(p["in"], p["name"].lower()): p for p in i.get("parameters", [])}
        for k in sorted(set(cpar) ^ set(ipar)):
            errors.append("%s: parameter %s only in the %s" % (where, k, "contract" if k in cpar else "code"))
        for k in sorted(set(cpar) & set(ipar)):
            if bool(cpar[k].get("required")) != bool(ipar[k].get("required")):
                errors.append("%s: parameter %s required differs" % (where, k))
            compare_schema("%s param %s" % (where, k[1]), cdoc, cpar[k].get("schema", {}), idoc, ipar[k].get("schema", {}), errors)
        cb, ib = c.get("requestBody"), i.get("requestBody")
        if bool(cb) != bool(ib):
            errors.append("%s: request body only in the %s" % (where, "contract" if cb else "code"))
        elif cb:
            compare_schema(where + " body", cdoc, cb["content"]["application/json"]["schema"], idoc, ib["content"]["application/json"]["schema"], errors)
        missing_codes = set(i.get("responses", {})) - set(c.get("responses", {}))
        if missing_codes:
            errors.append("%s: status codes %s returned by the code are not in the contract" % (where, sorted(missing_codes)))
        csuccess = sorted(x for x in c.get("responses", {}) if x.startswith("2"))
        isuccess = sorted(x for x in i.get("responses", {}) if x.startswith("2"))
        if csuccess != isuccess:
            errors.append("%s: success code %s in contract, %s in code" % (where, csuccess, isuccess))
        cpublic = c.get("security", cdoc.get("security")) == []
        ipublic = not i.get("security")
        if cpublic != ipublic:
            errors.append("%s: %s in contract but %s in code" % (where, "public" if cpublic else "protected", "public" if ipublic else "protected"))
        isch = i.get("responses", {}).get(isuccess[0] if isuccess else "", {}).get("content", {}).get("application/json", {}).get("schema", {})
        if isch and (resolve(idoc, isch).get("properties") or resolve(idoc, isch).get("items")):   # the code declares a response model: it must match too
            csch = c["responses"][csuccess[0]]["content"]["application/json"]["schema"]
            compare_schema(where + " response", cdoc, csch, idoc, isch, errors)
    return errors


@pytest.mark.parametrize("service", sorted(SERVICES))
def test_rest_contract_matches_the_code(service):
    errors = compare(service)
    assert not errors, "\n" + "\n".join(errors)


def test_graphql_contract_matches_the_code():
    out = subprocess.run([sys.executable, "-c", "from catalog.main import schema; print(schema.as_str())"],
                         cwd=os.path.join(ROOT, "services"), env={**os.environ, **ENV}, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr[-2000:]
    code = build_schema(out.stdout)
    spec = build_schema(open(os.path.join(ROOT, "contracts", "catalog.graphql"), encoding="utf-8").read())
    changes = [("code removes/changes", c.description) for c in find_breaking_changes(spec, code) + find_dangerous_changes(spec, code)]
    changes += [("contract lacks", c.description) for c in find_breaking_changes(code, spec) + find_dangerous_changes(code, spec)]
    assert not changes, "\n" + "\n".join("%s: %s" % c for c in changes)
