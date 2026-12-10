# SPDX-License-Identifier: GPL-3.0-or-later
{
  description = "ostracker-web: OS Tracker in the browser (a shell for running it and its tests from source)";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
      ];
      forAll = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      # `nix develop`: Python with the web app's packages (nixpkgs' versions, not the pinned ones
      # in requirements.txt: those are for the image), OS Tracker's signature checkers, actionlint.
      # OS Tracker's code comes from ../ostracker/src (PYTHONPATH, see CLAUDE.md).
      devShells = forAll (pkgs: {
        default = pkgs.mkShell {
          packages = [
            (pkgs.python3.withPackages (ps: [
              ps.fastapi
              ps.uvicorn
              ps.jinja2
              ps.python-multipart
              ps.markdown-it-py
              ps.tzdata
              ps.httpx # the tests' client
            ]))
            pkgs.sequoia-sqv
            pkgs.gnupg
            pkgs.signify
            pkgs.openssl
            pkgs.actionlint
          ];
          shellHook = ''
            export PYTHONPATH="$PWD/src:$PWD/../ostracker/src''${PYTHONPATH:+:$PYTHONPATH}"
          '';
        };
      });
    };
}
