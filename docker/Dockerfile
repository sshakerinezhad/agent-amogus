# Sandbox image for `code_execution.mode: docker`.
#
#   docker build -t amogus-runner docker/
#
# Containers run with no network, so everything the target project needs to
# run its tests must be installed here. For a project with dependencies,
# extend this image (e.g. COPY requirements.txt + pip install) and set the
# scenario's code_execution.docker_image to your tag.
#
# BASE lets you build from a mirror if Docker Hub rate-limits you, e.g.
#   --build-arg BASE=mirror.gcr.io/library/python:3.12-slim
ARG BASE=python:3.12-slim
FROM ${BASE}
RUN pip install --no-cache-dir pytest ruff
