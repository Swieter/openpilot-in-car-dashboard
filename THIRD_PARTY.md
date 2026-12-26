# Other people's work in this repo

This repo is MIT licensed (see [LICENSE](LICENSE)). These parts come from elsewhere and keep their own notices.

| Source | What is used here | License |
|---|---|---|
| [Astro UX Design System](https://www.astrouxds.com), Rocket Communications, Inc. ([source](https://github.com/RocketCommunicationsInc/astro)) | Color values and design rules, copied into the style blocks of `dashboard/index.html` and `dashboard/phone.html`. None of its components, icons or fonts. | [Astro's own license](licenses/ASTRO-UXDS.txt) |
| [openpilot](https://github.com/commaai/openpilot), comma.ai | `schema/log.capnp`, `custom.capnp` and `deprecated.capnp` from version 1.0. The camera math in `dashboard/overlay.py` and the following distance formula in `dashboard/index.html` are rewritten from its code. | [MIT](licenses/OPENPILOT.txt) |
| [opendbc](https://github.com/commaai/opendbc), comma.ai | `schema/car.capnp`, and the starting point for the Honda signals in `dashboard/honda_can.py` and `dashboard/van.py` | [MIT](licenses/OPENDBC.txt) |
| [Cap'n Proto](https://capnproto.org) | `schema/include/c++.capnp` | MIT, notice in the file |

Installed separately and not included: [pycapnp](https://github.com/capnproto/pycapnp) (BSD 2-Clause) and [python-zstandard](https://github.com/indygreg/python-zstandard) (BSD 3-Clause).

Rocket Communications, comma.ai and Honda have nothing to do with this project and don't endorse it. Their names are used only to say what it works with.
