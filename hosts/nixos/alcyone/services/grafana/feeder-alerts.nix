let
  rule = uid: title: expr: duration: description: {
    inherit uid title;
    for = duration;
    notification_settings.receiver = "default";
    annotations = {
      summary = title;
      inherit description;
    };
    condition = "B";
    execErrState = "KeepLast";
    noDataState = "KeepLast";
    data = [
      {
        refId = "A";
        datasourceUid = "prometheus-default";
        relativeTimeRange = {
          from = 600;
          to = 0;
        };
        model = {
          inherit expr;
          refId = "A";
          instant = true;
          range = false;
          intervalMs = 1000;
          maxDataPoints = 43200;
        };
      }
      {
        refId = "B";
        datasourceUid = "__expr__";
        model = {
          refId = "B";
          type = "threshold";
          expression = "A";
          datasource = {
            type = "__expr__";
            uid = "__expr__";
          };
          conditions = [
            {
              type = "query";
              query.params = ["B"];
              evaluator = {
                type = "gt";
                params = [0];
              };
              operator.type = "and";
              reducer.type = "last";
            }
          ];
        };
      }
    ];
  };
in {
  name = "feeder";
  folder = "alerts";
  interval = "30s";
  orgId = 1;
  rules = [
    (rule "feeder-offline" "Feeder offline" ''1 - feeder_online{job="feeder-monitor"}'' "3m"
      "Merope cannot reach the feeder. Meals can still run offline.")
    (rule "feeder-fault" "Feeder fault" ''feeder_faults{job="feeder-monitor"}'' "0s"
      "Check the feeder. Last reported fault bitmap: {{ $values.A.Value }}.")
    (rule "feeder-missed" "Missing meal report" ''feeder_last_meal_missed{job="feeder-monitor"}'' "0s"
      "No matching portion report arrived for the last meal. Check the bowl before feeding manually.")
    (rule "feeder-unobserved" "Meal not verified" ''feeder_last_meal_unobserved{job="feeder-monitor"}'' "0s"
      "Monitoring was interrupted during the last meal. Check the bowl; dispensing is unknown.")
  ];
}
