// Asana IDs for the TEAMster project. None are secret.
module.exports = {
  WORKSPACE: "913513768672",
  PROJECT: "1205971774138578",
  SECTIONS: {
    backlog: "1205971774138580",
    inProgress: "1205971774138589",
    ready: "1205971774138588",
  },
  TYPE_FIELD: "1206105656565586",
  TYPE_OPTIONS: { issue: "1206105656565588", pr: "1206105656565587" },
  COMMIT_FIELD: "1209611337484662",
  COMMIT_OPTIONS: {
    refactor: "1209611337484663",
    fix: "1209611337484664",
    feat: "1209611337484665",
    build: "1209611337484666",
    chore: "1209611337484667",
    ci: "1209611337484668",
    perf: "1209611337484669",
    docs: "1209611337484670",
    style: "1209611337484671",
    test: "1209611337484672",
    revert: "1209611337484673",
  },
  // GitHub login -> Asana user GID. A login missing here gets an unassigned task.
  USER_MAP: {
    cbini: "6657200933414",
    anthonygwalters: "167465498720650",
    cristinabaldor: "1200890350131533",
    CGibson17: "1201480941855502",
    GabyRangelB: "1205152889460012",
    kevinverhoff: "1159432635245942",
    giselebartley: "1208437718927205",
    baribradley: "1192835179610559",
  },
  WINDOW_DAYS: 30,
  BOT: "dependabot[bot]",
};
