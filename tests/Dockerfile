FROM ubuntu:24.04
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openssh-server systemd python3 iproute2 && rm -rf /var/lib/apt/lists/*
ARG WITH_PRIVATE_NETWORK=0
RUN if [ "$WITH_PRIVATE_NETWORK" = 1 ]; then \
      apt-get -o Acquire::Retries=3 update -qq \
      && DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 install -y -qq network-manager wireguard-tools iputils-ping \
      && rm -rf /var/lib/apt/lists/*; \
    fi
COPY support_usb /app/support_usb
COPY usb /app/usb
COPY provision/hermes /app/provision/hermes
COPY tests /app/tests
WORKDIR /app
CMD ["/lib/systemd/systemd"]
