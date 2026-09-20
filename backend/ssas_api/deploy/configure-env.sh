#!/usr/bin/env bash
set -euo pipefail

if [[ ${EUID} -ne 0 ]]; then
  echo "configure-env.sh must run as root" >&2
  exit 1
fi

public_base_url=${1:-http://127.0.0.1}
read -r -s -p "PostgreSQL ssas_api password: " database_password
echo

jwt_secret=$(openssl rand -hex 32)
otp_secret=$(openssl rand -hex 32)
target_dir=/etc/ssas
target_file=${target_dir}/ssas-api.env
temporary_file=$(mktemp)
trap 'rm -f "${temporary_file}"' EXIT

install -d -o root -g www-data -m 0750 "${target_dir}"
umask 0077
{
  printf 'SSAS_DATABASE_DSN=postgresql://ssas_api:%s@127.0.0.1:5432/ssas\n' "${database_password}"
  printf 'SSAS_JWT_SECRET=%s\n' "${jwt_secret}"
  printf 'SSAS_OTP_SECRET=%s\n' "${otp_secret}"
  printf 'SSAS_PUBLIC_BASE_URL=%s\n' "${public_base_url}"
  printf 'SSAS_COOKIE_SECURE=false\n'
  printf 'SSAS_SESSION_HOURS=8\n'
  printf 'SSAS_OTP_MINUTES=10\n'
  printf 'SSAS_ALLOW_ANY_OTP=false\n'
  printf 'SSAS_MAIL_MODE=disabled\n'
  printf 'SSAS_SMTP_HOST=\n'
  printf 'SSAS_SMTP_PORT=587\n'
  printf 'SSAS_SMTP_USERNAME=\n'
  printf 'SSAS_SMTP_PASSWORD=\n'
  printf 'SSAS_SMTP_FROM=\n'
  printf 'SSAS_SMTP_STARTTLS=true\n'
  printf 'SSAS_GOOGLE_CLIENT_ID=\n'
  printf 'SSAS_GOOGLE_CLIENT_SECRET=\n'
  printf 'SSAS_GITHUB_CLIENT_ID=\n'
  printf 'SSAS_GITHUB_CLIENT_SECRET=\n'
} > "${temporary_file}"
install -o root -g www-data -m 0640 "${temporary_file}" "${target_file}"
