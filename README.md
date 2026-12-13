# <img src="./assets/images/logo_44.png" alt="Tlum Logo" width="32px"/> Tlum: Language Learning Application
[![License: CC BY-NC-ND 4.0](https://img.shields.io/badge/License-CC_BY--NC--ND_4.0-lightgrey.svg)](https://creativecommons.org/licenses/by-nc-nd/4.0/)
[![Test Status](https://github.com/lyskouski/app-language/actions/workflows/verify.yml/badge.svg)](https://github.com/lyskouski/app-language/actions/workflows/verify.yml)
[![Build Status](https://github.com/lyskouski/app-language/actions/workflows/build.yml/badge.svg)](https://github.com/lyskouski/app-language/actions/workflows/build.yml)

**Tlum** - open source code (whitebox) cross-platform language learning application leverages the power of natural language processing to
pinpoint pronunciation gaps, and machine learning to boost vocabulary proficiency.

[![Watch the video](./docs/design-flow/presentation_video.png)](https://youtu.be/CUIGxWp74DI)

| Type                     | Alpha Version         | Pre-Release                   | Release                       |
| ------------------------ | ----------------------| ----------------------------- | ----------------------------- |
| ![Apple](./docs/design-flow/icons/apple.png) iOS (Apple Store)        | [tlum_iOS.ipa](https://github.com/lyskouski/app-language/releases/latest) | [TestFlight: Tlum](https://testflight.apple.com/join/SbZND3au) | [![iOS Apple Store](./docs/design-flow/badges/ios.png)](https://apps.apple.com/app/tlum/id6472675986) |
| ![Android](./docs/design-flow/icons/android.png) Android (Google Play)    | [tlum_Android.aab](https://github.com/lyskouski/app-language/releases/latest) | [Google Play](https://play.google.com/store/apps/details?id=com.tercad.tlum) | [![Google Play](./docs/design-flow/badges/google.png)](https://play.google.com/store/apps/details?id=com.tercad.tlum) |
| ![Android](./docs/design-flow/icons/android.png) Android (Galaxy Store)   | [tlum_Android.aab](https://github.com/lyskouski/app-language/releases/latest) | [Galaxy Store](https://galaxystore.samsung.com/detail/com.tercad.tlum) | [![Galaxy Store](./docs/design-flow/badges/galaxy-store.png)](https://galaxystore.samsung.com/detail/com.tercad.tlum) |
| ![Android](./docs/design-flow/icons/android.png) Android (Huawei Gallery) | [tlum_Android.aab](https://github.com/lyskouski/app-language/releases/latest) | [App Gallery](https://appgallery.huawei.com/#/app/C109687773) | [![App Gallery](./docs/design-flow/badges/huawei.png)](https://appgallery.huawei.com/#/app/C109687773) |
| ![Linux](./docs/design-flow/icons/linux.png) Linux (Snap Store)       | [tlum_LinuxSnap.snap](https://github.com/lyskouski/app-language/releases/latest) | [![Tlum](https://snapcraft.io/tlum/badge.svg)](https://snapcraft.io/zwyka) | [![Snapcraft: Tlum](./docs/design-flow/badges/snap-store.png)](https://snapcraft.io/tlum) |
| ![Linux](./docs/design-flow/icons/linux.png) Linux (Flathub)          | [tlum_LinuxFlatpak.flatpak](https://github.com/lyskouski/app-language/releases/latest)  | Not applicable | [ ![Flathub: Fingrom](./docs/design-flow/badges/flathub.png) ](https://flathub.org/apps/com.tercad.tlum) |
| ![Linux](./docs/design-flow/icons/linux.png) Linux (AppImage)         | [Tlum-x86_64.AppImage](https://github.com/lyskouski/app-language/releases/latest) | [Pling Store](https://www.pling.com/p/2322736/) | [![App Image Hub](./docs/design-flow/badges/appimagehub.png)](https://www.appimagehub.com/p/2322736/) |
| ![Windows](./docs/design-flow/icons/windows.png) Windows (Partner Center) | [tlum_Windows.zip](https://github.com/lyskouski/app-language/releases/latest) | Not defined | [![Microsoft Store](./docs/design-flow/badges/windows.png)](https://apps.microsoft.com/detail/9nmkx9hvsvbp) |


## Functionality
- Create new language pairs
- Create new categories for language pairs
- Add new words to categories
- Import/export a language pair with all categories and words
- Pick files from any folder via the system file picker (Android Storage Access Framework, Flatpak portal)
- Light/dark interface mode
- Interface language (EN, BE, PL, PT-PT, PT-BR, FR, DE, UK, ZH-CN, ZH-TW, HI, UZ, FA, AR, AZ, JA, ES, IT, TR, KO, NL, CS, RO, KA, RU, ID)
- **Practices** (games):
    - Reading: read books and texts in the learned language
        - Double-tap a word or select a phrase to translate it
        - Listen to the pronunciation of the selection
        - Add the selection with its translation to a category of the dictionary
        - Keep a library of texts per category, with the last opened page and reading completeness
    - Checking: a word and its translation on the back of the card
    - Writing: a writing experience (write either an original text or a translation)
    - Listening: a writing experience based on sounds
    - Speaking: a pronunciation training tool

### Supported text formats (Reading)

| Format                      | Extensions                              | Notes                                                    |
| --------------------------- | --------------------------------------- | -------------------------------------------------------- |
| Plain text                  | `.txt`                                  |                                                          |
| Markdown                    | `.md`                                   |                                                          |
| HTML                        | `.html`, `.htm`, `.xhtml`               |                                                          |
| PDF                         | `.pdf`                                  | Text-based documents (scans without a text layer have nothing to read) |
| EPUB                        | `.epub`                                 | DRM-protected books are not supported                    |
| FictionBook                 | `.fb2`, `.fb2.zip`                      |                                                          |
| Microsoft Word              | `.doc`, `.dot`, `.docx`                 | Password-protected documents are not supported           |
| OpenDocument Text           | `.odt`                                  |                                                          |
| Rich Text Format            | `.rtf`                                  |                                                          |
| Compiled HTML Help          | `.chm`                                  |                                                          |
| DjVu                        | `.djvu`, `.djv`                         | Hidden text layer (OCR) only                             |
| Mobipocket / Kindle         | `.mobi`, `.prc`, `.azw`, `.azw3`        | DRM-protected books are not supported                    |
| Kindle KFX                  | `.kfx`, `.kfx-zip`                      | DRM-protected books are not supported                    |
| Kindle Print Replica        | `.azw4`                                 |                                                          |

## Screenshots

<img title="Tlum: Main Screen" src="./docs/design-flow/screenshots/1_main.png" width="240" /> . <img title="Tlum: Category" src="./docs/design-flow/screenshots/3_category.png" width="240" /> . <img title="Tlum: Checking" src="./docs/design-flow/screenshots/4_checking.png" width="240" />

<img title="Tlum: Writing" src="./docs/design-flow/screenshots/5_writing.png" width="240" /> . <img title="Tlum: Listening" src="./docs/design-flow/screenshots/6_listening.png" width="240" /> . <img title="Tlum: Speaking" src="./docs/design-flow/screenshots/7_speaking.png" width="240" />

## Support (Sponsorship)

As an open-source project, subscribing will not unlock any additional features in the app. However, it would serve as
an investment in the continuous evolution and improvement of the application. So, if you'd like to contribute
financially towards the efforts, please consider these options:

* [Github Sponsorship](https://github.com/users/lyskouski/sponsorship)
* [Paypal](https://www.paypal.me/terCAD)
* [Patreon](https://www.patreon.com/terCAD)
* [Donorbox](https://donorbox.org/tercad)

Or, [buy a :coffee:](https://www.buymeacoffee.com/lyskouski).

## Contributions

Any made contribution **is greatly appreciated** (also, by mentioning in `Contributors` section, `Release` notes, and
in the app `About` - `Contributors` as a gratitude), check [Contribution Section](./CONTRIBUTING.md) for more details.

However, if it's been chosen a contribution (not just typo corrections) to this repo, you agree that you're giving
me a non-exclusive license to use that content, as I (and my possible team) deem appropriate. You probably guessed
that already, but I just wanted to be extra clear on that.

## License & Copyright

The content herein are all &copy; 2025 **terCAD** Team (Viachaslau Lyskouski).

<a rel="license" href="http://creativecommons.org/licenses/by-nc-nd/4.0/"><img alt="Creative Commons License" style="border-width:0" src="https://i.creativecommons.org/l/by-nc-nd/4.0/88x31.png" /></a><br />This work is licensed under a <a rel="license" href="http://creativecommons.org/licenses/by-nc-nd/4.0/">Creative Commons Attribution-NonCommercial-NoDerivs 4.0 Unported License</a>:
- **Attribution**: provide a link to the license, and indicate if changes were made
- **NonCommercial**: cannot be used as a part of a commercial solution
- **NoDerivatives**: any modification (remix, transform, or build upon the material) cannot be distributed by your own.
  Push it back to the main repository (https://github.com/lyskouski/app-language) to unblock the distribution for made
  changes.

