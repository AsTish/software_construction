from conversion.plugins import FormatConversion

PLUGINS = [FormatConversion(source, 'KRSU') for source in ('PCMS2', 'CATS', 'EJUDGE')]
