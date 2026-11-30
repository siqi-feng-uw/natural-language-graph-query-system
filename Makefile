CXX ?= c++
CXXFLAGS = -std=c++17 -O2 -Wall -Wextra -pedantic
.PHONY: all test run eval clean bench faults
all: engine/graph_engine generator/rgen data/grt/bus.zip data/grt/lrt.zip
data/grt/bus.zip data/grt/lrt.zip:
	tar -xzf source.tar.gz $@
engine/graph_engine: engine/main.cpp engine/graph.cpp engine/graph.h
	$(CXX) $(CXXFLAGS) engine/main.cpp engine/graph.cpp -o $@
generator/rgen: generator/rgen.cpp generator/geometry.h generator/options.h
	$(CXX) $(CXXFLAGS) generator/rgen.cpp -o $@
test: all
	python3 -m unittest discover -s tests -v
run: all
	python3 app.py
eval: all
	python3 evaluate.py
bench: all
	python3 benchmark.py
faults: all
	python3 faults.py
clean:
	rm -f engine/graph_engine generator/rgen
