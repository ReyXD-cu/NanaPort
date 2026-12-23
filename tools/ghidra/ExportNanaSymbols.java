// Exporta la tabla de símbolos de Ghidra a CSV para documentar nombres.
// Uso headless (proyecto ya analizado):
//   analyzeHeadless <proyecto> <nombre> -process <programa> -noanalysis \
//       -scriptPath tools/ghidra \
//       -postScript ExportNanaSymbols.java <salida.csv>
// @category NanaPort

import java.io.File;
import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.symbol.Symbol;
import ghidra.program.model.symbol.SymbolIterator;

public class ExportNanaSymbols extends GhidraScript {

    private static String csvField(String value) {
        if (value == null) {
            return "";
        }
        boolean needsQuotes = value.indexOf(',') >= 0
                || value.indexOf('"') >= 0
                || value.indexOf('\n') >= 0
                || value.indexOf('\r') >= 0;
        if (!needsQuotes) {
            return value;
        }
        return '"' + value.replace("\"", "\"\"") + '"';
    }

    private static String hex(Address address) {
        if (address == null) {
            return "";
        }
        return String.format("0x%08X", address.getOffset());
    }

    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        if (args.length != 1) {
            printerr("uso: ExportNanaSymbols.java <salida.csv>");
            return;
        }
        File output = new File(args[0]);
        File parent = output.getParentFile();
        if (parent != null && !parent.exists() && !parent.mkdirs()) {
            printerr("no se puede crear el directorio " + parent);
            return;
        }

        List<Symbol> symbols = new ArrayList<>();
        SymbolIterator iterator =
                currentProgram.getSymbolTable().getAllSymbols(true);
        while (iterator.hasNext()) {
            symbols.add(iterator.next());
        }
        symbols.sort((left, right) -> {
            int byAddress = Long.compare(
                    left.getAddress().getOffset(),
                    right.getAddress().getOffset());
            return byAddress != 0
                    ? byAddress
                    : left.getName().compareTo(right.getName());
        });

        try (PrintWriter writer =
                new PrintWriter(output, StandardCharsets.UTF_8.name())) {
            writer.println(
                    "address,name,type,namespace,source,primary,external");
            for (Symbol symbol : symbols) {
                writer.println(String.join(",",
                        hex(symbol.getAddress()),
                        csvField(symbol.getName()),
                        csvField(symbol.getSymbolType().toString()),
                        csvField(symbol.getParentNamespace().getName()),
                        csvField(symbol.getSource().toString()),
                        Boolean.toString(symbol.isPrimary()),
                        Boolean.toString(symbol.isExternal())));
            }
        }
        println("Exportados " + symbols.size() + " símbolos a "
                + output.getAbsolutePath());
    }
}
