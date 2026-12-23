// Exporta un inventario CSV estable de funciones para cruzarlo con Rizin.
// Uso headless:
//   analyzeHeadless <proyecto> <nombre> -import <elf> \
//       -processor r5900:LE:32:default \
//       -scriptPath tools/ghidra \
//       -postScript ExportNanaFunctions.java <salida.csv>
// @category NanaPort

import java.io.File;
import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;

import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.address.AddressSetView;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.FunctionIterator;
import ghidra.program.model.symbol.Reference;

public class ExportNanaFunctions extends GhidraScript {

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
            printerr("uso: ExportNanaFunctions.java <salida.csv>");
            return;
        }
        File output = new File(args[0]);
        File parent = output.getParentFile();
        if (parent != null && !parent.exists() && !parent.mkdirs()) {
            printerr("no se puede crear el directorio " + parent);
            return;
        }

        int count = 0;
        try (PrintWriter writer =
                new PrintWriter(output, StandardCharsets.UTF_8.name())) {
            writer.println(
                    "entry,name,size,body_min,body_max,ranges,callers,jumpers,"
                    + "thunk,external,noreturn,param_count");
            FunctionIterator functions =
                    currentProgram.getFunctionManager().getFunctions(true);
            while (functions.hasNext()) {
                Function function = functions.next();
                AddressSetView body = function.getBody();
                int callers = 0;
                int jumpers = 0;
                for (Reference reference : getReferencesTo(function.getEntryPoint())) {
                    if (reference.getReferenceType().isCall()) {
                        callers++;
                    } else if (reference.getReferenceType().isJump()) {
                        jumpers++;
                    }
                }
                writer.println(String.join(",",
                        hex(function.getEntryPoint()),
                        csvField(function.getName()),
                        Long.toString(body.getNumAddresses()),
                        hex(body.getMinAddress()),
                        hex(body.getMaxAddress()),
                        Integer.toString(body.getNumAddressRanges()),
                        Integer.toString(callers),
                        Integer.toString(jumpers),
                        Boolean.toString(function.isThunk()),
                        Boolean.toString(function.isExternal()),
                        Boolean.toString(function.hasNoReturn()),
                        Integer.toString(function.getParameterCount())));
                count++;
            }
        }
        println("Exportadas " + count + " funciones a " + output.getAbsolutePath());
    }
}
