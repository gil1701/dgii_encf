from setuptools import find_packages, setup

from dgii_encf import __version__


setup(
    name="dgii_encf",
    version=__version__,
    description="Gestión de comprobantes fiscales electrónicos DGII para ERPNext",
    packages=find_packages(),
    include_package_data=True,
    zip_safe=False,
    python_requires=">=3.10",
    install_requires=["lxml>=5.0", "qrcode>=7.4,<9", "requests>=2.31", "signxml>=4.0,<5"],
    extras_require={
        "qr-pdf-validation": ["Pillow>=9.0", "PyMuPDF>=1.22", "zxing-cpp>=2.2"],
    },
)