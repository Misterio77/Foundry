{
  lib,
  pkgs,
  ...
}: let
  name = "PT-BR-MULTi-HD";
  json = pkgs.formats.json {};
  spec = implementation: value: {
    inherit implementation;
    name = implementation;
    required = true;
    negate = false;
    fields = {inherit value;};
  };
  title = spec "ReleaseTitleSpecification";
  language = spec "LanguageSpecification";
  # Both parsers miss PT-BR. Never infer the region from BR, POR or MULTi alone.
  br = ''\b(?:pt[ ._-]?br|por[ ._-]?br|brazilian[ ._-]+portuguese|portugu[eê]s[ ._-]+brasileiro|dublad[oa])\b'';
  sub = ''(?:sub(?:title)?s?|leg(?:endas?|endad[oa])?)'';
  subLanguage = ''(?:${br}|\bbrazilian\b)'';
  subsOrPTPT = title ''(?:\b${sub}[\W_]+${subLanguage}|${subLanguage}[\W_]+${sub}\b|\bpt[ ._-]?pt\b)'';
  multi = title ''\b(?:multi(?:\d+)?|dual(?:[ ._-]?audio)?)\b(?![\W_]*${sub}\b)'';
  formats = service: let
    brazilian = language (
      if service == "sonarr"
      then 33
      else 30
    );
    original = (language (-2)) // {name = "Original language";};
    cf = label: score: specifications: {
      name = label;
      trash_id = builtins.hashString "md5" "foundry:${service}:${label}";
      trash_scores.default = score;
      includeCustomFormatWhenRenaming = false;
      inherit specifications;
    };
  in [
    (cf "No PT-BR audio evidence" (-10000) [
      ((title br) // {negate = true;})
      (brazilian // {negate = true;})
    ])
    (cf "PT-BR subtitles or PT-PT" (-10000) [subsOrPTPT])
    (cf "Multiple audio tracks" 300 [multi])
    (cf "Multiple audio tracks with original" 500 [multi original])
    # Some releases list both audio languages instead of using a MULTi marker.
    (cf "PT-BR and original audio listed" 800 [
      brazilian
      original
      (brazilian
        // {
          name = "Another language";
          fields = brazilian.fields // {exceptLanguage = true;};
        })
      (multi // {negate = true;})
    ])
  ];
  # Gate on audio independently of bonuses: neither preference can admit a release alone.
  profile = service: let
    cfs = formats service;
  in {
    inherit name;
    trash_id = builtins.hashString "md5" "foundry:${service}:${name}";
    language = "Any";
    upgradeAllowed = true;
    minFormatScore = 0;
    cutoffFormatScore = 800;
    minUpgradeFormatScore = 1;
    cutoff = "Bluray|WEB 1080p";
    items = [
      {
        name = "Bluray|WEB 1080p";
        allowed = true;
        items = ["Bluray-1080p" "WEBDL-1080p" "WEBRip-1080p"];
      }
      {
        name = "Bluray-720p";
        allowed = true;
      }
    ];
    formatItems = lib.listToAttrs (map (cf: lib.nameValuePair cf.name cf.trash_id) cfs);
  };
  services = ["sonarr" "radarr"];
  paths = lib.genAttrs services (s: {
    custom_formats = ["${s}/cf"];
    quality_profiles = ["${s}/qp"];
  });
  entry = path: value: {
    name = path;
    path = json.generate (baseNameOf path) value;
  };
  provider = pkgs.linkFarm "pt-br-guide" ([(entry "metadata.json" {json_paths = paths;})] ++ lib.concatMap (s: [(entry "${s}/qp/hd.json" (profile s))] ++ map (cf: entry "${s}/cf/${cf.trash_id}.json" cf) (formats s)) services);
  settings = json.generate "settings.yml" {
    resource_providers = [
      {
        name = "foundry";
        type = "trash-guides";
        path = provider;
      }
    ];
  };
in {
  systemd.services.recyclarr.serviceConfig.BindReadOnlyPaths = ["${settings}:/var/lib/recyclarr/settings.yml"];
  services.recyclarr.configuration = lib.genAttrs services (s: {
    "main-${s}".quality_profiles = [
      {
        inherit (profile s) trash_id;
        reset_unmatched_scores.enabled = true;
      }
    ];
  });
}
