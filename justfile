set positional-arguments

# Forward arguments literally to the installed command, including --owner.
makeghrepo *args:
    @makeghrepo "$@"

catalog:
    @makeghrepo --catalog
