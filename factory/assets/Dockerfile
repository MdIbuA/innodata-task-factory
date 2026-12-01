FROM __BASE_IMAGE__

# Optional extra CA certificates, for building behind a TLS-intercepting proxy.
# The directory normally holds only a README, which makes this a no-op.
COPY extra-certs/ /usr/local/share/ca-certificates/extra/
RUN update-ca-certificates >/dev/null 2>&1 || true
ENV PIP_CERT=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    GIT_SSL_CAINFO=/etc/ssl/certs/ca-certificates.crt \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore

WORKDIR __WORKDIR__
# Fetch exactly the base commit. A depth-1 fetch means no upstream history after the
# base commit (which could reveal the reference solution) exists in the image.
RUN git init -q . \
 && git remote add origin __REPO_URL__ \
 && git fetch -q --depth 1 origin __BASE_COMMIT__ \
 && git checkout -q -b task FETCH_HEAD \
 && git remote remove origin \
 && git config --global user.email "task@factory.local" \
 && git config --global user.name "task-factory" \
 && test "$(git rev-parse HEAD)" = "__BASE_COMMIT__"

RUN __INSTALL_CMD__

# Build-time guard: the existing test suite must import and collect cleanly at the base commit.
# (Pass/fail of every existing test is measured by the task factory inside this exact image;
#  tests that depend on tools absent from the image are excluded from PASS_TO_PASS.)
RUN python -m pytest -q -p no:cacheprovider --collect-only >/dev/null
