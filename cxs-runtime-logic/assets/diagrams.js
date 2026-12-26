(function () {
  if (typeof mermaid === 'undefined') {
    return;
  }
  mermaid.initialize({
    startOnLoad: true,
    theme: 'neutral',
    securityLevel: 'loose',
    fontFamily: '"Instrument Sans","PingFang SC","Microsoft YaHei",system-ui,sans-serif',
    themeVariables: {
      fontSize: '14px',
      primaryColor: '#EFEEE7',
      primaryTextColor: '#16181A',
      primaryBorderColor: '#B9B7AA',
      lineColor: '#5C625E',
      secondaryColor: '#E3EFE9',
      tertiaryColor: '#F7F6F1',
      noteBkgColor: '#F2F1EA',
      noteTextColor: '#16181A',
      noteBorderColor: '#B9B7AA'
    },
    flowchart: { curve: 'basis', useMaxWidth: true, htmlLabels: true, padding: 14 },
    sequence: { useMaxWidth: true, mirrorActors: false, actorMargin: 46, boxMargin: 8, messageMargin: 34 }
  });
})();
