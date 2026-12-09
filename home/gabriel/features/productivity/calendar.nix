{
  home.persistence = {
    "/persist".directories = [
      "Calendars"
      "Contacts"
      ".local/share/vdirsyncer"
    ];
  };

  accounts.calendar.basePath = "Calendars";
  accounts.contact.basePath = "Contacts";

  programs.vdirsyncer.enable = true;
  services.vdirsyncer.enable = true;
}
