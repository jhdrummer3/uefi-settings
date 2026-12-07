{ pkgs ? import <nixpkgs> { } }:

pkgs.python3Packages.buildPythonApplication {
  pname = "uefi-settings";
  version = "1.0.0";
  format = "other";
  src = pkgs.lib.cleanSource ./.;
  nativeBuildInputs = [ (pkgs.wrapGAppsHook3 or pkgs.wrapGAppsHook) pkgs.gobject-introspection ];
  buildInputs = [ pkgs.gtk3 pkgs.at-spi2-core pkgs.gsettings-desktop-schemas ];
  propagatedBuildInputs = [ pkgs.python3Packages.pygobject3 ];
  dontWrapGApps = true;
  doCheck = true;
  checkPhase = "python3 tests/test_core.py";
  installPhase = ''
    for f in uefi_core uefi_demo; do
      install -Dm644 $f.py $out/${pkgs.python3.sitePackages}/$f.py
    done
    install -Dm755 uefi_settings.py $out/bin/uefi-settings
    install -Dm755 uefi_settings_helper.py $out/bin/uefi-settings-helper
    install -Dm644 uefi-settings.desktop $out/share/applications/uefi-settings.desktop
  '';
  preFixup = ''
    makeWrapperArgs+=("''${gappsWrapperArgs[@]}" --set UEFI_SETTINGS_HELPER "$out/bin/uefi-settings-helper")
  '';
  meta = {
    description = "Accessible program to find and change UEFI firmware settings";
    mainProgram = "uefi-settings";
  };
}
