.PHONY: setup demo test evaluate

setup demo test evaluate:
	$(MAKE) -C ClinicOS-Backend $@
