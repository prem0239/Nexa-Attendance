"""Release switch for servers that still have the Phase 3 database schema."""

# Enable only with the attendance_reports migration installed. The reporting
# dashboards, exports and calculator can run on either schema.
EXTENDED = False
