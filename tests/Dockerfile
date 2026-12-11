FROM ubuntu:24.04
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openssh-server systemd python3 iproute2 && rm -rf /var/lib/apt/lists/*
COPY support_usb /app/support_usb
COPY usb /app/usb
COPY provision/hermes /app/provision/hermes
COPY tests /app/tests
WORKDIR /app
CMD ["/lib/systemd/systemd"]
