from re import search
from setuptools import setup
import setup_translate

pkg = 'Extensions.PiconBrowser'
with open('PiconBrowser/__init__.py', encoding='utf-8') as f:
    version = search(r'__version__ = "([^"]+)"', f.read()).group(1)  # The version is only kept there.

setup(name='enigma2-plugin-extensions-piconbrowser',
       version=version,
       description="Downloads picons for the channels of your bouquets and keeps them up to date",
       package_dir={pkg: 'PiconBrowser'},
       packages=[pkg],
       package_data={pkg: ['*.png', '*.xml', 'locale/*/LC_MESSAGES/*.mo']},
       cmdclass=setup_translate.cmdclass,  # for translation
      )
