# Zugpost für CachyOS und Arch Linux. Installieren mit: makepkg -si
pkgname=zugpost
pkgver=0.17.1
pkgrel=1
pkgdesc="E-Mail, Kalender, Kontakte, Aufgaben und Notizen in einem Programm"
arch=('any')
license=('GPL-3.0-or-later')
depends=('python' 'pyside6' 'qt6-base' 'qt6-svg' 'qt6-webengine' 'qt6-translations' 'python-dateutil' 'python-keyring' 'python-cryptography' 'gnupg' 'tzdata' 'hicolor-icon-theme')
optdepends=('kwallet: Passwörter speichern unter KDE Plasma'
            'gnome-keyring: Passwörter speichern unter GNOME und anderen Oberflächen'
            'hunspell: Rechtschreibprüfung'
            'hunspell-de: deutsches Wörterbuch'
            'hunspell-en_us: englisches Wörterbuch'
            'espeak-ng: Nachrichten vorlesen'
            'libpst: Outlook-Dateien (.pst) importieren'
            'sound-theme-freedesktop: Töne bei Nachrichten und Erinnerungen'
            'libnotify: Benachrichtigungen ohne Infobereich')
source=()

package() {
  cd "$startdir"
  install -d "$pkgdir/usr/share/zugpost/zugpost"
  install -m644 zugpost/*.py "$pkgdir/usr/share/zugpost/zugpost/"
  python -m compileall -q -s "$pkgdir" "$pkgdir/usr/share/zugpost"
  install -Dm755 data/zugpost.sh "$pkgdir/usr/bin/zugpost"
  install -Dm644 data/zugpost.desktop "$pkgdir/usr/share/applications/zugpost.desktop"
  install -Dm644 data/zugpost.svg "$pkgdir/usr/share/icons/hicolor/scalable/apps/zugpost.svg"
  install -Dm644 LIESMICH.md "$pkgdir/usr/share/doc/zugpost/LIESMICH.md"
  install -Dm644 NEUIGKEITEN.md "$pkgdir/usr/share/doc/zugpost/NEUIGKEITEN.md"
}
