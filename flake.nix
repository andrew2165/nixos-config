{
  description = "NixOS configurations & more";

  inputs = {

    nixpkgs-24-11.url = "github:nixos/nixpkgs/nixos-24.11";
    nixpkgs-25-11.url = "github:nixos/nixpkgs/nixos-25.11";
    nixpkgs-unstable.url = "github:nixos/nixpkgs/nixos-unstable";
    nixpkgs.url = "github:nixos/nixpkgs/nixos-26.11";

    # home-manager, used for managing user configuration
    home-manager = {
      url = "github:nix-community/home-manager/release-26.11";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    # NixOS WSL
    nixos-wsl.url = "github:nix-community/NixOS-WSL/main";

    # Agenix for secrets Management. Can be run ad hoc with:
    # nix run github:ryantm/agenix -- --help
    # nix run github:ryantm/agenix -- -e wifi-pswd.age
    agenix.url = "github:ryantm/agenix";

    # Nixos-generators for building live images, sd card, etc.
    nixos-generators = {
      url = "github:nix-community/nixos-generators";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    # NixOS 26.11 removed the Raspberry Pi kernel from Nixpkgs. Keep this input
    # on a revision that provides the Pi 3 kernel used by nixPi.
    nixos-hardware = {
      url = "github:NixOS/nixos-hardware/master";
    };
  };

  outputs = {
      self,
      nixpkgs,
      nixpkgs-24-11,
      nixpkgs-25-11,
      nixpkgs-unstable,
      home-manager,
      nixos-generators,
      nixos-hardware,
      agenix,
      nixos-wsl,
      ...
    }@input:{
      # Defining my Nixos Configurations
      nixosConfigurations = {
        nixosDesktop = nixpkgs.lib.nixosSystem {
          system = "x86_64-linux";
          specialArgs = { inherit nixpkgs-unstable; };
          modules = [
            ./hosts/nixosDesktop/configuration.nix
            agenix.nixosModules.default
            {
              environment.systemPackages = [ agenix.packages."x86_64-linux".default ];
              age.identityPaths = [ "/home/andrew/.ssh/id_ed25519" ];
            }
          ];
        };

        nixosVM = nixpkgs.lib.nixosSystem {
          system = "x86_64-linux";
          modules = [
            ./hosts/nixosVM/configuration.nix
            agenix.nixosModules.default
            {
              environment.systemPackages = [ agenix.packages."x86_64-linux".default ];
              age.identityPaths = [ "/home/andrew/.ssh/id_ed25519" ];
              age.secrets."wifi-pswd".file = ./secrets/wifi-pswd.age;
              age.secrets."nixpi-andrew-pswd".file = ./secrets/nixpi-andrew-pswd.age;
              age.secrets."tailscale-auth-key1.age".file = ./secrets/tailscale-auth-key1.age;
            }

            # make home-manager as a module of nixos
            # so that home-manager configuration will be deployed automatically when executing `nixos-rebuild switch`
            home-manager.nixosModules.home-manager
            {
              home-manager.useGlobalPkgs = true;
              home-manager.useUserPackages = true;

              home-manager.users.andrew = import ./hosts/nixosVM/home.nix;

              # Optionally, use home-manager.extraSpecialArgs to pass arguments to home.nix
            }
          ];
        };

        mbpVM = nixpkgs.lib.nixosSystem {
          system = "x86_64-linux";
          modules = [
            ./hosts/mbpVM/configuration.nix
          ];
        };

        internalServer = nixpkgs.lib.nixosSystem {
          system = "x86_64-linux";
          modules = [
            ./hosts/internalServer/configuration.nix
            agenix.nixosModules.default
            {
              environment.systemPackages = [ agenix.packages."x86_64-linux".default ];
              age.identityPaths = [ "/home/andrew/.ssh/id_ed25519" ];
            }
          ];
        };

        wright-flyer2 = nixpkgs.lib.nixosSystem {
          specialArgs.caddyPkgs = import nixpkgs-unstable { system = "x86_64-linux"; };
          system = "x86_64-linux";
          modules = [
            ./hosts/wright-flyer2/configuration.nix
            agenix.nixosModules.default
            {
              environment.systemPackages = [ agenix.packages."x86_64-linux".default ];
              age.identityPaths = [ "/home/andrew/.ssh/id_ed25519" ];
            }
          ];
        };

        talaria = nixpkgs.lib.nixosSystem {
          system = "x86_64-linux";
          modules = [
            ./hosts/talaria/configuration.nix
            agenix.nixosModules.default
            {
              environment.systemPackages = [ agenix.packages."x86_64-linux".default ];
            }
          ];
        };

        # WSL used as a build node
        nixos-wsl = nixpkgs.lib.nixosSystem {
          system = "x86_64-linux";
          modules = [
            nixos-wsl.nixosModules.default
            ./hosts/nixos-wsl/configuration.nix
          ];
        };

        tekkit-server = nixpkgs.lib.nixosSystem {
          system = "x86_64-linux";
          modules = [
            ./hosts/tekkit-server/configuration.nix
          ];
        };
      };

      # For Remote Deploy
      # colmena apply --impure
      colmena = {
        meta = {
          nixpkgs = import nixpkgs {
            system = "x86_64-linux";
            #overlays = [ ];
          };
          specialArgs = { inherit agenix nixos-hardware; };
        };

        # note: nixPi-ups config moved to private repo
        nixPi = {
          deployment = {
            targetHost = "192.168.0.137";
            targetUser = "root";
          };
          imports = [
            agenix.nixosModules.default
            ./hosts/raspberryPI/configuration.nix
            ./hosts/raspberryPI/configuration2.nix
            nixos-hardware.nixosModules.raspberry-pi-3
            {
              environment.systemPackages = [ agenix.packages."aarch64-linux".default ];
              #age.identityPaths = [ "/home/andrew/.ssh/id_ed25519" ];
              #age.secrets."nixpi-andrew-pswd".file = ./secrets/nixpi-andrew-pswd.age;
              #age.secrets."tailscale-auth-key1.age".file = ./secrets/tailscale-auth-key1.age;
            }
          ];
        };
      };

      # Nixos-Generators
      # run: sudo nix build .#liveISO
      packages.x86_64-linux = {
        # Run these drivers with nix run so QEMU can reach image registries.
        internalServer-integration = (nixpkgs.legacyPackages.x86_64-linux.testers.runNixOSTest
          (import ./tests/internalServer)).driver;
        internalServer-smoke = (nixpkgs.legacyPackages.x86_64-linux.testers.runNixOSTest
          (import ./tests/internalServer-smoke.nix)).driver;
        wright-flyer2-integration = (nixpkgs.legacyPackages.x86_64-linux.testers.runNixOSTest
          (import ./tests/wright-flyer2 {
            caddyPkgs = nixpkgs-unstable.legacyPackages.x86_64-linux;
            hostCaddy = self.nixosConfigurations.wright-flyer2.config.services.caddy.package;
          })).driver;
        caddy-wright-flyer = self.nixosConfigurations.wright-flyer2.config.services.caddy.package;
        liveISO = nixos-generators.nixosGenerate {
          system = "x86_64-linux";
          modules = [
            ./hosts/liveISO/configuration.nix
            agenix.nixosModules.default
            {
              environment.systemPackages = [ agenix.packages."x86_64-linux".default ];
              age.identityPaths = [ "/home/andrew/.ssh/id_ed25519" ];
              age.secrets."wifi-pswd".file = ./secrets/wifi-pswd.age;
              age.secrets."nixpi-andrew-pswd".file = ./secrets/nixpi-andrew-pswd.age;
            }
          ];
          format = "iso";
        };
      };
      # sudo nix build .#raspberryPiSD --system aarch64-linux
      # But must have cross compilation enabled, see nixos-generators documentation
      packages.aarch64-linux = {
        raspberryPiSD = nixos-generators.nixosGenerate {
          system = "aarch64-linux";
          modules = [
            ./hosts/raspberryPI/configuration.nix
            nixos-hardware.nixosModules.raspberry-pi-3
            # agenix.nixosModules.default
            # {
            #   environment.systemPackages = [ agenix.packages."aarch64-linux".default ];
            #   age.identityPaths = [ "/home/andrew/.ssh/id_ed25519" ];
            #   age.secrets."wifi-pswd".file = ../secrets/wifi-pswd.age;
            #   age.secrets."nixpi-andrew-pswd".file = ../secrets/nixpi-andrew-pswd.age;
            #   age.secrets."nixpi-andrew-pswd".path = "/nix/store/secrets/nixpi-andrew-pswd.age";
            # }
          ];
          format = "sd-aarch64";
        };
      };
    };
}
