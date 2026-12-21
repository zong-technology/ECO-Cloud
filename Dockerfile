FROM mcr.microsoft.com/dotnet/sdk:8.0.428-bookworm-slim@sha256:1b955f179b02df4f0eb5fadedaa898cbe44d620a64aab52eec72c8e91d1355b5 AS reader
WORKDIR /src
COPY local-agent/ .
RUN dotnet publish DeskBox.Reader.csproj -c Release --no-self-contained -o /out

FROM scratch AS wheels
COPY requirements.lock /requirements.lock

FROM python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 ECO_DATA_DIR=/data \
    DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1 DOTNET_ROOT=/usr/share/dotnet \
    DESKBOX_READER=/opt/deskbox-reader/DeskBox.Reader.dll DESKBOX_DOTNET=/usr/share/dotnet/dotnet
COPY --from=reader /usr/share/dotnet/dotnet /usr/share/dotnet/dotnet
COPY --from=reader /usr/share/dotnet/host /usr/share/dotnet/host
COPY --from=reader /usr/share/dotnet/shared/Microsoft.NETCore.App /usr/share/dotnet/shared/Microsoft.NETCore.App
COPY --from=reader /out/ /opt/deskbox-reader/
COPY requirements.lock .
ARG ECO_PIP_OFFLINE=0
RUN --mount=type=bind,from=wheels,target=/wheels \
    if [ "$ECO_PIP_OFFLINE" = 1 ]; then set -- --no-index --find-links=/wheels; else set --; fi; \
    pip install --no-cache-dir --disable-pip-version-check --require-hashes --only-binary=:all: "$@" -r requirements.lock
COPY VERSION .
COPY backend/ backend/
COPY home_node/ home_node/
COPY database/ database/
COPY manifests/ manifests/
COPY apps/dist/ apps/dist/
COPY deploy/entrypoint.py /app/deploy/entrypoint.py
RUN chmod -R a+rX /app /opt/deskbox-reader /usr/share/dotnet \
    && install -d -o 1000 -g 1000 -m 0700 /data
USER 1000:1000
ENTRYPOINT ["python","/app/deploy/entrypoint.py"]
CMD ["api"]
