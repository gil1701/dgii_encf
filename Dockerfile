ARG FRAPPE_IMAGE=custom:16
FROM ${FRAPPE_IMAGE}

USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends pkg-config procps \
    && rm -rf /var/lib/apt/lists/*

USER frappe
WORKDIR /home/frappe/frappe-bench

RUN set -eu; \
    git clone --depth 1 --branch version-16 https://github.com/frappe/frappe.git /tmp/dgii-frappe; \
    rm -rf apps/frappe; mv /tmp/dgii-frappe apps/frappe; \
    git clone --depth 1 --branch version-16 https://github.com/frappe/erpnext.git /tmp/dgii-erpnext; \
    rm -rf apps/erpnext; mv /tmp/dgii-erpnext apps/erpnext; \
    git clone --depth 1 --branch version-16 https://github.com/frappe/crm.git /tmp/dgii-crm; \
    rm -rf apps/crm; mv /tmp/dgii-crm apps/crm; \
    git clone --depth 1 --branch version-16 https://github.com/frappe/helpdesk.git /tmp/dgii-helpdesk; \
    rm -rf apps/helpdesk; mv /tmp/dgii-helpdesk apps/helpdesk; \
    git clone --depth 1 --branch version-16 https://github.com/frappe/hrms.git /tmp/dgii-hrms; \
    rm -rf apps/hrms; mv /tmp/dgii-hrms apps/hrms; \
    git clone --depth 1 --branch version-16 https://github.com/frappe/payments.git /tmp/dgii-payments; \
    rm -rf apps/payments; mv /tmp/dgii-payments apps/payments; \
    git clone --depth 1 --branch version-16 https://github.com/BrainWise-DEV/POSNext.git /tmp/dgii-pos-next; \
    rm -rf apps/pos_next; mv /tmp/dgii-pos-next apps/pos_next; \
    git clone --depth 1 --branch master https://github.com/hrgadesha/price_lookup.git /tmp/dgii-price-lookup; \
    rm -rf apps/price_lookup; mv /tmp/dgii-price-lookup apps/price_lookup; \
    git clone --depth 1 --branch develop https://github.com/frappe/telephony.git /tmp/dgii-telephony; \
    rm -rf apps/telephony; mv /tmp/dgii-telephony apps/telephony; \
    bench setup requirements --python frappe erpnext crm helpdesk hrms payments pos_next price_lookup telephony; \
    bench setup requirements --node frappe erpnext crm helpdesk hrms payments pos_next price_lookup telephony

WORKDIR /home/frappe/frappe-bench/apps/dgii_encf

COPY dgii_encf ./dgii_encf
COPY tests ./tests
COPY setup.py MANIFEST.in README.md ./

RUN /home/frappe/frappe-bench/env/bin/python -m pip install --no-cache-dir -e .
RUN ln -s /home/frappe/frappe-bench/apps/dgii_encf/dgii_encf/public /home/frappe/frappe-bench/assets/dgii_encf

WORKDIR /home/frappe/frappe-bench

RUN ls -1 apps > sites/apps.txt

RUN bench set-config -gp socketio_port 9000 && bench build