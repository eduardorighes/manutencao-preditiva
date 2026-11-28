"""uv run preparar — prepara o ambiente antes do `docker compose up`.

1. Verifica os pré-requisitos (Docker em execução, dados do C-MAPSS presentes).
2. Gera senhas aleatórias em src/secrets/ (uma por serviço e por fábrica).
3. Gera a CA própria e o certificado TLS do broker com a biblioteca `cryptography`.
4. Gera o arquivo `passwd` do Mosquitto.

Já existindo, senhas e certificados são mantidos. Use --forcar para gerar tudo de novo
(nesse caso apague também o volume do MongoDB: `docker compose down -v`).
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import ipaddress
import os
import secrets
import shutil
import subprocess
import sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from ferramentas.caminhos import BROKER, CERTS, SECRETS, dados_presentes

FABRICAS = ["f0", "f1", "f2", "f3"]
USUARIOS_MQTT = FABRICAS + ["ingestao", "inferencia", "monitor"]
USUARIOS_MONGO = ["root", "ingestao", "treino", "inferencia", "dashboard"]


def verificar_prerequisitos() -> bool:
    ok = True
    if shutil.which("docker") is None:
        print("✗ Docker não encontrado no PATH. Instale o Docker (veja o README).")
        ok = False
    else:
        r = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"], capture_output=True, text=True)
        if r.returncode != 0:
            print("✗ O Docker está instalado, mas não está em execução. Abra o Docker Desktop "
                  "(Windows/macOS) ou rode `sudo systemctl start docker` (Linux).")
            ok = False
        else:
            print(f"✓ Docker em execução (versão {r.stdout.strip()})")
            r = subprocess.run(["docker", "compose", "version", "--short"], capture_output=True, text=True)
            if r.returncode != 0:
                print("✗ Plugin Docker Compose não encontrado (comando `docker compose`).")
                ok = False
            else:
                print(f"✓ Docker Compose {r.stdout.strip()}")
    if dados_presentes():
        print("✓ Dados do C-MAPSS presentes em src/dados/")
    else:
        print("✗ Dados do C-MAPSS ausentes. Rode: uv run baixar-dados")
        ok = False
    return ok


def gerar_senhas(forcar: bool) -> dict[str, str]:
    SECRETS.mkdir(parents=True, exist_ok=True)
    senhas: dict[str, str] = {}
    for nome in [f"mqtt_{u}" for u in USUARIOS_MQTT] + [f"mongo_{u}" for u in USUARIOS_MONGO]:
        arquivo = SECRETS / f"{nome}.txt"
        if forcar or not arquivo.exists():
            arquivo.write_text(secrets.token_urlsafe(24), encoding="utf-8")
        senhas[nome] = arquivo.read_text(encoding="utf-8").strip()
    print(f"✓ Senhas em {SECRETS} ({len(senhas)} arquivos)")
    return senhas


def _salvar_chave(chave, caminho) -> None:
    caminho.write_bytes(chave.private_bytes(serialization.Encoding.PEM,
                                            serialization.PrivateFormat.PKCS8,
                                            serialization.NoEncryption()))


def gerar_certificados(forcar: bool) -> None:
    CERTS.mkdir(parents=True, exist_ok=True)
    if not forcar and all((CERTS / n).exists() for n in ("ca.crt", "broker.crt", "broker.key")):
        print(f"✓ Certificados já existem em {CERTS}")
        return
    agora = dt.datetime.now(dt.UTC)
    validade = agora + dt.timedelta(days=825)

    ca_chave = ec.generate_private_key(ec.SECP256R1())
    ca_nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CA Projeto Manutencao Preditiva")])
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_nome).issuer_name(ca_nome)
        .public_key(ca_chave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(agora - dt.timedelta(minutes=5)).not_valid_after(validade)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                     content_commitment=False, key_encipherment=False,
                                     data_encipherment=False, key_agreement=False,
                                     encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_chave.public_key()), critical=False)
        .sign(ca_chave, hashes.SHA256())
    )

    chave = ec.generate_private_key(ec.SECP256R1())
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "broker")]))
        .issuer_name(ca_nome)
        .public_key(chave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(agora - dt.timedelta(minutes=5)).not_valid_after(validade)
        # o nome "broker" (rede do Compose) e "localhost" (testes a partir do host) no SAN
        .add_extension(x509.SubjectAlternativeName([
            x509.DNSName("broker"), x509.DNSName("localhost"),
            x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_chave.public_key()), critical=False)
        .sign(ca_chave, hashes.SHA256())
    )
    (CERTS / "ca.crt").write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    _salvar_chave(ca_chave, CERTS / "ca.key")
    (CERTS / "broker.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    _salvar_chave(chave, CERTS / "broker.key")
    # o container do broker copia a chave e ajusta o dono antes de iniciar o Mosquitto
    os.chmod(CERTS / "broker.key", 0o600)
    print(f"✓ CA e certificado do broker gerados em {CERTS}")


def hash_mosquitto(senha: str) -> str:
    """Mesmo formato do `mosquitto_passwd` do Mosquitto 2 ($7$ = PBKDF2-SHA512)."""
    iteracoes = 20000
    sal = secrets.token_bytes(64)
    resumo = hashlib.pbkdf2_hmac("sha512", senha.encode("utf-8"), sal, iteracoes, dklen=64)
    return f"$7${iteracoes}${base64.b64encode(sal).decode()}${base64.b64encode(resumo).decode()}"


def gerar_passwd(senhas: dict[str, str]) -> None:
    linhas = [f"{u}:{hash_mosquitto(senhas[f'mqtt_{u}'])}" for u in USUARIOS_MQTT]
    (BROKER / "passwd").write_text("\n".join(linhas) + "\n", encoding="utf-8")
    os.chmod(BROKER / "passwd", 0o600)
    print(f"✓ Arquivo passwd do Mosquitto gerado ({len(linhas)} usuários)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--forcar", action="store_true", help="gera senhas e certificados de novo")
    args = parser.parse_args()
    print("Verificando pré-requisitos...")
    ok = verificar_prerequisitos()
    senhas = gerar_senhas(args.forcar)
    gerar_certificados(args.forcar)
    gerar_passwd(senhas)
    if not ok:
        sys.exit("\nCorrija os itens marcados com ✗ antes de rodar `docker compose up`.")
    print("\nTudo pronto. Próximo passo: docker compose up --build -d")


if __name__ == "__main__":
    main()
