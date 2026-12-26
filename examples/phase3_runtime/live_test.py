"""Disposable Phase 3 live test. Run only after the platform Phase 3 rollout."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import requests
from kubernetes import client as k8s, config as k8s_config
from kubernetes.stream import stream

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).parent
KEYS = Path(os.environ.get('GHOSTSHIP_KEYS_PATH', str(ROOT / '.local/deployd-local/platform_keys.json')))
KUBECONFIG = os.environ.get('KUBECONFIG', '/tmp/deployd-phase1.kubeconfig')
KUBE_CONTEXT = os.environ.get('GHOSTSHIP_KUBE_CONTEXT', 'k3d-deployd-local')
API = os.environ.get('GHOSTSHIP_API_URL', 'http://api.ghostship.localtest.me:8081')
INGRESS = os.environ.get('GHOSTSHIP_INGRESS_URL', 'http://127.0.0.1:8081')
NODE = os.environ.get('GHOSTSHIP_K3D_NODE', 'k3d-deployd-local-server-0')
IMAGE = 'localhost/phase3-runtime'


def command(*args: str, input_bytes: bytes | None = None) -> str:
    result = subprocess.run(args, input=input_bytes, capture_output=True, check=True)
    return result.stdout.decode().strip()


def check(response: requests.Response, expected: int = 200) -> dict:
    if response.status_code != expected:
        raise AssertionError(f'HTTP {response.status_code}, expected {expected}: {response.text[:500]}')
    return response.json()


def build_image(label: str) -> str:
    tag = f'{IMAGE}:{label}'
    rows = command('docker', 'exec', NODE, 'ctr', '-n', 'k8s.io', 'images', 'ls').splitlines()
    for row in rows:
        if row.startswith(tag + ' '):
            digest_ref = f'{IMAGE}@{row.split()[2]}'
            if any(existing.startswith(digest_ref + ' ') for existing in rows):
                return digest_ref
    command('docker', 'build', '--pull=false', '--build-arg', f'NEXT_PUBLIC_LABEL={label}', '-t', tag, str(HERE))
    producer = subprocess.Popen(['docker', 'save', tag], stdout=subprocess.PIPE)
    assert producer.stdout is not None
    consumer = subprocess.run(
        ['docker', 'exec', '-i', NODE, 'ctr', '-n', 'k8s.io', 'images', 'import', '--digests', '-'],
        stdin=producer.stdout, capture_output=True,
    )
    producer.stdout.close()
    if producer.wait() or consumer.returncode:
        raise RuntimeError('Local image import failed')
    rows = command('docker', 'exec', NODE, 'ctr', '-n', 'k8s.io', 'images', 'ls').splitlines()
    row = next(row for row in rows if row.startswith(tag + ' '))
    manifest_digest = row.split()[2]
    digest_ref = f'{IMAGE}@{manifest_digest}'
    command('docker', 'exec', NODE, 'ctr', '-n', 'k8s.io', 'images', 'tag', '--force', tag, digest_ref)
    return digest_ref


def wait_deployment(http: requests.Session, deployment_id: str) -> dict:
    for _ in range(180):
        row = check(http.get(f'{API}/api/v1/deployments/{deployment_id}', timeout=10))
        if row['status'] in {'active', 'failed', 'rolled_back', 'rollback_failed', 'superseded'}:
            assert row['status'] == 'active', row
            return row
        time.sleep(1)
    raise TimeoutError(f'deployment {deployment_id} did not finish')


def runtime(hostname: str) -> dict:
    response = requests.get(INGRESS, headers={'Host': hostname}, timeout=10)
    return check(response)


def assert_secret_encrypted(core: k8s.CoreV1Api, environment_id: str) -> None:
    safe_id = str(uuid.UUID(environment_id))
    sql = (
        "SELECT count(*), bool_and(plain_value IS NULL), "
        "bool_and(encrypted_value IS NOT NULL) "
        "FROM environment_variables WHERE environment_id = '"
        + safe_id + "' AND key = 'PHASE3_DUMMY_SECRET'"
    )
    output = stream(core.connect_get_namespaced_pod_exec, 'platform-db-0', 'gs-platform',
                    command=['psql', '-U', 'ghostship', '-d', 'ghostship', '-t', '-A', '-c', sql],
                    stderr=True, stdin=False, stdout=True, tty=False)
    count, null_plain, encrypted = output.strip().split('|')
    assert int(count) >= 1 and null_plain == 't' and encrypted == 't'


def assert_image_archive_has_no_secret(tag: str, secrets: tuple[str, ...]) -> None:
    process = subprocess.Popen(['docker', 'save', tag], stdout=subprocess.PIPE)
    assert process.stdout is not None
    needles = [value.encode() for value in secrets]
    overlap = b''
    while True:
        chunk = process.stdout.read(1024 * 1024)
        if not chunk:
            break
        window = overlap + chunk
        assert all(needle not in window for needle in needles)
        overlap = window[-128:]
    assert process.wait() == 0


def main() -> None:
    keys = json.loads(KEYS.read_text())
    http = requests.Session()
    check(http.post(f'{API}/api/v1/auth/login', json={
        'email': keys['OPERATOR_EMAIL'], 'password': keys['OPERATOR_PASSWORD']}, timeout=10))
    assert check(http.get(f'{API}/api/v1/auth/me', timeout=10))['email'] == keys['OPERATOR_EMAIL']
    k8s_config.load_kube_config(config_file=KUBECONFIG, context=KUBE_CONTEXT)
    core = k8s.CoreV1Api()
    apps = k8s.AppsV1Api()

    slug = f'phase3-runtime-{uuid.uuid4().hex[:6]}'
    created = check(http.post(f'{API}/api/v1/projects', json={
        'slug': slug, 'allowed_image_prefix': IMAGE,
        'default_port': 8080, 'ready_path': '/readyz', 'health_path': '/healthz',
        'auto_deploy': False, 'pr_previews_enabled': False,
    }, timeout=10), 201)
    project_id = created['id']
    env = created['production_environment']
    env_id = env['id']
    namespace = env['namespace']
    hostname = env['hostname']
    print(json.dumps({'project_id': project_id, 'environment_id': env_id, 'namespace': namespace}))
    # Keep this canary out of exception messages and test logs.
    canary = 'dummy_' + uuid.uuid4().hex
    canary_sha = hashlib.sha256(canary.encode()).hexdigest()
    try:
        project = check(http.patch(f'{API}/api/v1/projects/{project_id}', json={
            'public_build_args': {'NEXT_PUBLIC_LABEL': 'blue'}}, timeout=10))
        assert project['public_build_args'] == {'NEXT_PUBLIC_LABEL': 'blue'}
        variable = check(http.post(f'{API}/api/v1/environments/{env_id}/variables', json={
            'key': 'PHASE3_RUNTIME_LABEL', 'value': 'runtime-one', 'kind': 'config'}, timeout=10), 201)
        assert variable['value'] == 'runtime-one'
        secret = check(http.post(f'{API}/api/v1/environments/{env_id}/variables', json={
            'key': 'PHASE3_DUMMY_SECRET', 'value': canary, 'kind': 'secret'}, timeout=10), 201)
        assert secret['value'] == '••••' and canary not in str(secret)
        version = secret['version']
        variables = check(http.get(f'{API}/api/v1/environments/{env_id}/variables', timeout=10))
        assert canary not in str(variables)
        assert_secret_encrypted(core, env_id)

        blue = build_image('blue')
        deployed = check(http.post(f'{API}/api/v1/environments/{env_id}/deploy', json={
            'image_ref': blue}, timeout=10), 202)
        wait_deployment(http, deployed['deployment_id'])
        first = runtime(hostname)
        assert first == {'buildLabel': 'blue', 'runtimeLabel': 'runtime-one',
                         'secretPresent': True, 'secretSha256': canary_sha}, first

        # Runtime config and secret update must take effect on a new rollout.
        check(http.post(f'{API}/api/v1/environments/{env_id}/variables', json={
            'key': 'PHASE3_RUNTIME_LABEL', 'value': 'runtime-two', 'kind': 'config'}, timeout=10), 201)
        new_canary = 'dummy_' + uuid.uuid4().hex
        new_sha = hashlib.sha256(new_canary.encode()).hexdigest()
        updated = check(http.post(f'{API}/api/v1/environments/{env_id}/variables', json={
            'key': 'PHASE3_DUMMY_SECRET', 'value': new_canary, 'kind': 'secret'}, timeout=10), 201)
        version = updated['version']
        assert_secret_encrypted(core, env_id)
        project = check(http.patch(f'{API}/api/v1/projects/{project_id}', json={
            'public_build_args': {'NEXT_PUBLIC_LABEL': 'green'}}, timeout=10))
        assert project['public_build_args']['NEXT_PUBLIC_LABEL'] == 'green'
        green = build_image('green')
        deployed = check(http.post(f'{API}/api/v1/environments/{env_id}/deploy', json={
            'image_ref': green}, timeout=10), 202)
        wait_deployment(http, deployed['deployment_id'])
        second = runtime(hostname)
        assert second == {'buildLabel': 'green', 'runtimeLabel': 'runtime-two',
                          'secretPresent': True, 'secretSha256': new_sha}, second

        deleted = check(http.delete(
            f'{API}/api/v1/environments/{env_id}/variables/PHASE3_DUMMY_SECRET',
            params={'version': version}, timeout=10))
        assert canary not in str(deleted) and new_canary not in str(deleted)
        deployed = check(http.post(f'{API}/api/v1/environments/{env_id}/deploy', json={
            'image_ref': green}, timeout=10), 202)
        wait_deployment(http, deployed['deployment_id'])
        third = runtime(hostname)
        assert third['buildLabel'] == 'green' and third['runtimeLabel'] == 'runtime-two'
        assert third['secretPresent'] is False and third['secretSha256'] is None, third

        secret_object = core.read_namespaced_secret('app-secrets', namespace)
        assert 'PHASE3_DUMMY_SECRET' not in (secret_object.data or {})
        deployment = apps.read_namespaced_deployment('app', namespace)
        assert deployment.metadata.labels['ghostship.io/environment-id'] == env_id
        pods = core.list_namespaced_pod(namespace, label_selector=f'ghostship.io/environment-id={env_id}').items
        assert pods
        for pod in pods:
            logs = core.read_namespaced_pod_log(pod.metadata.name, namespace, tail_lines=200)
            assert canary not in logs and new_canary not in logs
        for label in ('blue', 'green'):
            history = command('docker', 'history', '--no-trunc', '--format', '{{.CreatedBy}}', f'{IMAGE}:{label}')
            assert canary not in history and new_canary not in history
            assert_image_archive_has_no_secret(f'{IMAGE}:{label}', (canary, new_canary))
        print(json.dumps({'result': 'pass', 'build_refs': [blue, green],
                          'runtime': [
                              {'buildLabel': item['buildLabel'],
                               'runtimeLabel': item['runtimeLabel'],
                               'secretPresent': item['secretPresent']}
                              for item in (first, second, third)]}))
    finally:
        response = http.delete(f'{API}/api/v1/projects/{project_id}', timeout=10)
        print(json.dumps({'cleanup_project_id': project_id,
                          'cleanup_status': response.status_code}))


if __name__ == '__main__':
    main()
