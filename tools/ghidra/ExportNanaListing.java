// Exporta el estado del listing (instrucción/datos/indefinido) en un rango.
// Uso:
//   analyzeHeadless <proyecto> <nombre> -process SLPM_659.14 -noanalysis \
//       -scriptPath tools/ghidra -postScript ExportNanaListing.java <inicio> <fin> <salida.csv>
// @category NanaPort

import java.io.File;
import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;

import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.CodeUnit;
import ghidra.program.model.listing.Data;
import ghidra.program.model.listing.Instruction;
import ghidra.program.model.listing.Listing;

public class ExportNanaListing extends GhidraScript {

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
        return "\"" + value.replace("\"", "\"\"") + "\"";
    }

    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        if (args.length < 3) {
            println("Uso: ExportNanaListing.java <inicio> <fin> <salida.csv>");
            return;
        }
        Address start = toAddr(args[0]);
        Address end = toAddr(args[1]);
        File outFile = new File(args[2]);
        Listing listing = currentProgram.getListing();

        try (PrintWriter out = new PrintWriter(outFile, StandardCharsets.UTF_8)) {
            out.println("address,kind,size,mnemonic,text");
            Address addr = start;
            while (addr != null && addr.compareTo(end) < 0) {
                CodeUnit cu = listing.getCodeUnitAt(addr);
                if (cu == null) {
                    out.println(String.format("0x%08X,undefined,1,,",
                            addr.getOffset()));
                    addr = addr.add(1);
                    continue;
                }
                String kind;
                String mnemonic = "";
                if (cu instanceof Instruction) {
                    Instruction ins = (Instruction) cu;
                    boolean isCall = ins.getFlowType().isCall();
                    boolean isJump = ins.getFlowType().isJump();
                    kind = isCall ? "call" : (isJump ? "jump" : "instruction");
                    mnemonic = ins.getMnemonicString();
                } else if (listing.getDefinedDataAt(cu.getMinAddress()) != null) {
                    kind = "data";
                } else {
                    kind = "undefined";
                }
                String text = cu.toString();
                out.println(String.format("0x%08X,%s,%d,%s,%s",
                        cu.getAddress().getOffset(), kind,
                        cu.getLength(), csvField(mnemonic), csvField(text)));
                addr = cu.getMaxAddress().add(1);
            }
        }
        println("Listado escrito en " + outFile.getAbsolutePath());
    }
}
