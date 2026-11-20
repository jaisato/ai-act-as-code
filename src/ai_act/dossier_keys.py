"""Generate an isolated identity for synthetic dossier demonstrations."""

from datetime import UTC, datetime, timedelta

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def demo_identity() -> tuple[str, bytes, bytes]:
    now = datetime.now(UTC)
    root = ec.generate_private_key(ec.SECP256R1())
    signer = ec.generate_private_key(ec.SECP256R1())
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "AAC synthetic demo trust root")])
    certificates = []
    for private, is_root in ((root, True), (signer, False)):
        subject = (
            issuer
            if is_root
            else x509.Name(
                [
                    x509.NameAttribute(NameOID.COMMON_NAME, "AAC synthetic demo dossier signer"),
                ]
            )
        )
        public = private.public_key()
        builder = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(public)
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=365))
            .add_extension(
                x509.BasicConstraints(ca=is_root, path_length=0 if is_root else None), critical=True
            )
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(public), critical=False)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(root.public_key()),
                critical=False,
            )
            .add_extension(
                x509.KeyUsage(True, False, False, False, False, is_root, is_root, False, False),
                critical=True,
            )
        )
        if not is_root:
            builder = builder.add_extension(
                x509.ExtendedKeyUsage([ExtendedKeyUsageOID.EMAIL_PROTECTION]),
                critical=True,
            )
        certificates.append(
            builder.sign(root, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)
        )
    root_pem, leaf_pem = certificates
    private_pem = signer.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return root_pem.decode("ascii"), leaf_pem + root_pem, private_pem
