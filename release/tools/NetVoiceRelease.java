import java.io.File;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyFactory;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.PrivateKey;
import java.security.PublicKey;
import java.security.Signature;
import java.security.cert.Certificate;
import java.security.spec.X509EncodedKeySpec;
import java.util.Arrays;
import java.util.Base64;
import java.util.HashMap;
import java.util.HexFormat;
import java.util.Map;

/**
 * Cryptographic helper for release/tools/prepare_release.py, run as a JDK single-file program
 * ({@code java NetVoiceRelease.java <command> ...}). It uses the same JCA algorithm the app uses to verify
 * (SHA256withECDSA, DER signatures, P-256 SubjectPublicKeyInfo key ids).
 *
 * <p>Passwords are read only from this process's environment (set by the release tool after secure terminal input),
 * never from arguments, and are never printed. Output is public information only.
 *
 * <pre>
 *   metadata-public-key --keystore P12 --alias A      env NETVOICE_METADATA_PASSWORD  -> "keyid base64(SPKI)"
 *   apk-certificate     --keystore JKS --alias A      env NETVOICE_KEYSTORE_PASSWORD  -> "sha256(certificate)"
 *   sign                --keystore P12 --alias A --in FILE   env NETVOICE_METADATA_PASSWORD -> base64(DER signature)
 *   verify              --spki B64 --signature B64 --in FILE                         -> "valid", exit 0, or exit 1
 *   key-id              --spki B64                                                   -> "keyid" (P-256 only)
 * </pre>
 */
public final class NetVoiceRelease {
    /** DER header of SEQUENCE{SEQUENCE{id-ecPublicKey, prime256v1}, BIT STRING(uncompressed point)}. */
    private static final byte[] P256_SPKI_PREFIX = HexFormat.of().parseHex("3059301306072a8648ce3d020106082a8648ce3d030107034200");
    private static final int P256_SPKI_LENGTH = 91;

    public static void main(String[] args) {
        try {
            if (args.length == 0) throw new IllegalArgumentException("missing command");
            Map<String, String> options = options(Arrays.copyOfRange(args, 1, args.length));
            switch (args[0]) {
                case "metadata-public-key" -> metadataPublicKey(options);
                case "apk-certificate" -> apkCertificate(options);
                case "sign" -> sign(options);
                case "verify" -> System.exit(verify(options) ? 0 : 1);
                case "key-id" -> System.out.println(keyId(requireP256(Base64.getDecoder().decode(required(options, "spki")))));
                default -> throw new IllegalArgumentException("unknown command " + args[0]);
            }
        } catch (Exception e) {
            // Exception messages from KeyStore never contain the password.
            System.err.println("NetVoiceRelease: " + e.getClass().getSimpleName() + ": " + e.getMessage());
            System.exit(2);
        }
    }

    private static void metadataPublicKey(Map<String, String> o) throws Exception {
        KeyStore store = load(required(o, "keystore"), "NETVOICE_METADATA_PASSWORD");
        Certificate certificate = store.getCertificate(required(o, "alias"));
        if (certificate == null) throw new IllegalStateException("alias not found in the metadata keystore");
        byte[] spki = requireP256(certificate.getPublicKey().getEncoded());
        System.out.println(keyId(spki) + " " + Base64.getEncoder().encodeToString(spki));
    }

    private static void apkCertificate(Map<String, String> o) throws Exception {
        KeyStore store = load(required(o, "keystore"), "NETVOICE_KEYSTORE_PASSWORD");
        String alias = required(o, "alias");
        if (!store.isKeyEntry(alias)) throw new IllegalStateException("alias is not a private-key entry in the APK keystore");
        System.out.println(hex(sha256(store.getCertificate(alias).getEncoded())));
    }

    private static void sign(Map<String, String> o) throws Exception {
        String variable = "NETVOICE_METADATA_PASSWORD";
        char[] password = password(variable);
        try {
            KeyStore store = load(required(o, "keystore"), variable);
            String alias = required(o, "alias");
            PrivateKey key = (PrivateKey) store.getKey(alias, password);
            if (key == null) throw new IllegalStateException("alias not found in the metadata keystore");
            PublicKey publicKey = store.getCertificate(alias).getPublicKey();
            requireP256(publicKey.getEncoded());
            byte[] data = Files.readAllBytes(Path.of(required(o, "in")));
            Signature signer = Signature.getInstance("SHA256withECDSA");
            signer.initSign(key);
            signer.update(data);
            byte[] der = signer.sign();
            // Self-check with the certificate's public key before anything is written.
            Signature check = Signature.getInstance("SHA256withECDSA");
            check.initVerify(publicKey);
            check.update(data);
            if (!check.verify(der)) throw new IllegalStateException("signature failed its own verification");
            System.out.println(Base64.getEncoder().encodeToString(der));
        } finally {
            Arrays.fill(password, '\0');
        }
    }

    private static boolean verify(Map<String, String> o) throws Exception {
        byte[] spki = requireP256(Base64.getDecoder().decode(required(o, "spki")));
        PublicKey key = KeyFactory.getInstance("EC").generatePublic(new X509EncodedKeySpec(spki));
        byte[] der = Base64.getDecoder().decode(required(o, "signature"));
        Signature verifier = Signature.getInstance("SHA256withECDSA");
        verifier.initVerify(key);
        verifier.update(Files.readAllBytes(Path.of(required(o, "in"))));
        boolean valid;
        try {
            valid = verifier.verify(der);
        } catch (java.security.SignatureException e) {
            valid = false;
        }
        System.out.println(valid ? "valid" : "invalid");
        return valid;
    }

    private static KeyStore load(String path, String passwordVariable) throws Exception {
        char[] password = password(passwordVariable);
        try {
            // Type detection plus integrity check (JKS and PKCS12 both verify their MAC with the password).
            return KeyStore.getInstance(new File(path), password);
        } finally {
            Arrays.fill(password, '\0');
        }
    }

    private static char[] password(String variable) {
        String value = System.getenv(variable);
        if (value == null || value.isEmpty()) throw new IllegalStateException(variable + " is not set");
        return value.toCharArray();
    }

    private static byte[] requireP256(byte[] spki) {
        if (spki.length != P256_SPKI_LENGTH || !Arrays.equals(Arrays.copyOf(spki, P256_SPKI_PREFIX.length), P256_SPKI_PREFIX)) {
            throw new IllegalArgumentException("key is not an EC P-256 (prime256v1) public key");
        }
        return spki;
    }

    private static String keyId(byte[] spki) throws Exception {
        return hex(sha256(spki));
    }

    private static byte[] sha256(byte[] data) throws Exception {
        return MessageDigest.getInstance("SHA-256").digest(data);
    }

    private static String hex(byte[] data) {
        return HexFormat.of().formatHex(data);
    }

    private static String required(Map<String, String> options, String name) {
        String value = options.get(name);
        if (value == null || value.isEmpty()) throw new IllegalArgumentException("missing --" + name);
        return value;
    }

    private static Map<String, String> options(String[] args) {
        Map<String, String> result = new HashMap<>();
        for (int i = 0; i < args.length; i += 2) {
            if (!args[i].startsWith("--") || i + 1 >= args.length) throw new IllegalArgumentException("bad option " + args[i]);
            result.put(args[i].substring(2), args[i + 1]);
        }
        return result;
    }
}
